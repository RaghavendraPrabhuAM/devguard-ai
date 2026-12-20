"""GitHub sign-in (OAuth), integration status, and manually starting a review."""

import secrets
import uuid
from collections.abc import Callable
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse

from app.api.deps import CurrentUser, DbDep, SettingsDep, not_found
from app.api.v1.webhooks import get_review_enqueuer
from app.core.ratelimit import limit_by_ip, limit_by_user
from app.core.security import TOKEN_TYPE_OAUTH_STATE, InvalidTokenError, create_token, decode_token
from app.integrations.github import GitHubClient, GitHubError
from app.integrations.github.client import exchange_oauth_code
from app.models import ReviewTrigger
from app.schemas import ReviewRunOut
from app.services import audit, users
from app.services import repositories as repo_service
from app.services import reviews as review_service
from app.services.github_access import client_for_repository
from app.services.webhooks import link_installations_to_user

router = APIRouter(tags=["github"])

STATE_COOKIE = "dg_oauth_nonce"


@router.get("/github/status")
def github_status(settings: SettingsDep):
    """Lets the dashboard show what is configured, without revealing any secret."""
    install_url = (
        f"https://github.com/apps/{settings.github_app_slug}/installations/new"
        if settings.github_app_slug
        else None
    )
    return {
        "app_configured": settings.github_app_configured,
        "oauth_configured": settings.github_oauth_configured,
        "webhook_secret_configured": settings.github_webhook_secret is not None,
        "public_token_configured": settings.github_token is not None,
        "install_url": install_url,
    }


@router.get("/auth/github/login", dependencies=[limit_by_ip("github_login", 20, 300)])
def github_login(settings: SettingsDep):
    if not settings.github_oauth_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GitHub sign-in not configured")
    nonce = secrets.token_urlsafe(24)
    # `state` is signed and expires in 10 minutes; the nonce cookie binds it to this browser,
    # so an attacker can't make a victim's browser finish the attacker's login (login CSRF).
    state = create_token(settings, nonce, token_type=TOKEN_TYPE_OAUTH_STATE, expires_minutes=10)
    query = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": f"{settings.public_api_url}{settings.api_prefix}/auth/github/callback",
            "state": state,
            "allow_signup": "true",
        }
    )
    resp = RedirectResponse(f"https://github.com/login/oauth/authorize?{query}")
    resp.set_cookie(
        STATE_COOKIE,
        nonce,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.environment == "production",
    )
    return resp


@router.get("/auth/github/callback")
def github_callback(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    dg_oauth_nonce: Annotated[str | None, Cookie()] = None,
):
    fail = RedirectResponse(f"{settings.frontend_url}/login?error=github")
    if not code or not state:
        return fail
    try:
        nonce = decode_token(settings, state, token_type=TOKEN_TYPE_OAUTH_STATE)["sub"]
    except InvalidTokenError:
        return fail
    if not dg_oauth_nonce or not secrets.compare_digest(nonce, dg_oauth_nonce):
        return fail
    try:
        gh_token = exchange_oauth_code(settings, code)
        with GitHubClient(settings, token=gh_token) as gh:
            profile = gh.get_authenticated_user()
            email = profile.get("email") or gh.get_primary_email()
    except GitHubError:
        return fail
    # The GitHub user token is used only for these two calls and then dropped.
    user = users.upsert_github_user(
        db,
        github_id=profile["id"],
        login=profile["login"],
        name=profile.get("name"),
        avatar_url=profile.get("avatar_url"),
        email=email,
    )
    linked = link_installations_to_user(db, user)
    audit.record(
        db,
        "user.login_github",
        actor_user_id=user.id,
        actor_label="user",
        target_type="user",
        target_id=user.id,
        details={"installations_linked": linked},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    token = create_token(settings, str(user.id))
    # Token goes in the URL *fragment*: browsers never send fragments to servers or proxies.
    resp = RedirectResponse(f"{settings.frontend_url}/auth/callback#token={token}")
    resp.delete_cookie(STATE_COOKIE)
    return resp


@router.post(
    "/repositories/{repo_id}/pulls/{number}/reviews",
    response_model=ReviewRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["reviews"],
    dependencies=[limit_by_user("start_review", 30, 3600)],
)
def start_review(
    repo_id: uuid.UUID,
    number: int,
    db: DbDep,
    settings: SettingsDep,
    user: CurrentUser,
    enqueue: Annotated[Callable[[str], None], Depends(get_review_enqueuer)],
):
    """Start a review by hand (e.g. for a public repo before the GitHub App is installed)."""
    repo = repo_service.get_repository_for_user(db, user, repo_id)
    if repo is None:
        raise not_found("Repository")
    if number < 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid PR number")
    try:
        with client_for_repository(settings, repo) as gh:
            data = gh.get_pull_request(repo.full_name, number)
    except GitHubError as exc:
        if exc.status == 404:
            raise not_found("Pull request") from None
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"GitHub error {exc.status}") from None
    pr = repo_service.upsert_pull_request(
        db,
        repo,
        number,
        title=(data.get("title") or "")[:500],
        author_login=(data.get("user") or {}).get("login"),
        state=data.get("state", "open"),
        head_sha=data["head"]["sha"],
        base_sha=data["base"]["sha"],
        head_ref=data["head"].get("ref"),
        base_ref=data["base"].get("ref"),
        html_url=data.get("html_url"),
    )
    run = review_service.create_review_run(db, pr, ReviewTrigger.manual)
    audit.record(
        db,
        "review.queued",
        actor_user_id=user.id,
        actor_label="user",
        target_type="review_run",
        target_id=run.id,
        details={"repository": repo.full_name, "pr": number, "trigger": "manual"},
    )
    db.commit()
    enqueue(str(run.id))
    return run
