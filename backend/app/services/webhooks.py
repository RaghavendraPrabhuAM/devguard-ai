"""GitHub webhook event handling (after the signature has been verified).

Handled events:
- installation (created / deleted / suspend / unsuspend)
- installation_repositories (added / removed)
- pull_request (opened / synchronize / reopened / ready_for_review) -> queue a review
Everything else is acknowledged and ignored.
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import (
    GitHubInstallation,
    PullRequest,
    Repository,
    ReviewRun,
    ReviewStatus,
    ReviewTrigger,
    User,
)
from app.services import audit
from app.services import repositories as repo_service
from app.services import reviews as review_service

logger = logging.getLogger(__name__)

REVIEW_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


@dataclass
class WebhookResult:
    status: str  # "queued", "ignored", "ok"
    detail: str = ""
    review_run_id: str | None = None


def handle_event(db: Session, event: str, delivery_id: str, payload: dict[str, Any]):
    if event == "ping":
        return WebhookResult("ok", "pong")
    if event == "installation":
        return _handle_installation(db, payload)
    if event == "installation_repositories":
        return _handle_installation_repositories(db, payload)
    if event == "pull_request":
        return _handle_pull_request(db, delivery_id, payload)
    return WebhookResult("ignored", f"event {event!r} not handled")


# ---------------------------------------------------------------- installations
def _upsert_installation(db: Session, payload: dict[str, Any]) -> GitHubInstallation:
    inst = payload["installation"]
    account = inst.get("account") or {}
    sender_id = (payload.get("sender") or {}).get("id")
    row = db.scalar(
        select(GitHubInstallation).where(GitHubInstallation.installation_id == inst["id"])
    )
    if row is None:
        row = GitHubInstallation(installation_id=inst["id"])
        db.add(row)
    row.account_login = account.get("login", "unknown")
    row.account_type = account.get("type", "User")
    row.installed_by_github_id = row.installed_by_github_id or sender_id
    if row.user_id is None and row.installed_by_github_id:
        user = db.scalar(select(User).where(User.github_id == row.installed_by_github_id))
        row.user_id = user.id if user else None
    db.flush()
    return row


def _add_repos(db: Session, installation: GitHubInstallation, repos: list[dict[str, Any]]):
    for r in repos:
        existing = repo_service.get_repository_by_full_name(db, r["full_name"])
        if existing is None:
            existing = Repository(full_name=r["full_name"])
            db.add(existing)
        existing.github_repo_id = r.get("id")
        existing.private = bool(r.get("private"))
        existing.installation_id = installation.id
        existing.owner_user_id = existing.owner_user_id or installation.user_id
        existing.is_active = True
    db.flush()


def _deactivate_repos(db: Session, full_names: list[str]) -> None:
    if full_names:
        db.execute(
            update(Repository)
            .where(Repository.full_name.in_(full_names))
            .values(is_active=False, installation_id=None)
        )


def _handle_installation(db: Session, payload: dict[str, Any]) -> WebhookResult:
    action = payload.get("action")
    installation = _upsert_installation(db, payload)
    if action == "created":
        _add_repos(db, installation, payload.get("repositories", []))
    elif action == "deleted":
        repos = db.scalars(
            select(Repository.full_name).where(Repository.installation_id == installation.id)
        ).all()
        _deactivate_repos(db, list(repos))
        db.delete(installation)
    elif action in ("suspend", "unsuspend"):
        installation.suspended = action == "suspend"
    audit.record(
        db,
        f"github.installation.{action}",
        actor_label="github",
        target_type="installation",
        target_id=str(payload["installation"]["id"]),
        details={"account": installation.account_login},
    )
    return WebhookResult("ok", f"installation {action}")


def _handle_installation_repositories(db: Session, payload: dict[str, Any]) -> WebhookResult:
    installation = _upsert_installation(db, payload)
    _add_repos(db, installation, payload.get("repositories_added", []))
    _deactivate_repos(db, [r["full_name"] for r in payload.get("repositories_removed", [])])
    return WebhookResult("ok", "repositories updated")


# ---------------------------------------------------------------- pull requests
def _handle_pull_request(db: Session, delivery_id: str, payload: dict[str, Any]) -> WebhookResult:
    action = payload.get("action")
    pr_data = payload["pull_request"]
    if action not in REVIEW_ACTIONS:
        return WebhookResult("ignored", f"action {action!r}")
    if pr_data.get("draft"):
        return WebhookResult("ignored", "draft PR (reviewed when marked ready)")

    repo = repo_service.get_repository_by_full_name(db, payload["repository"]["full_name"])
    if repo is None or not repo.is_active:
        return WebhookResult("ignored", "repository not connected")
    if not repo.auto_review:
        return WebhookResult("ignored", "automatic reviews are off for this repository")
    if payload.get("installation") and repo.installation is not None:
        if repo.installation.installation_id != payload["installation"]["id"]:
            return WebhookResult("ignored", "installation mismatch")
        if repo.installation.suspended:
            return WebhookResult("ignored", "installation suspended")

    if db.scalar(select(ReviewRun.id).where(ReviewRun.delivery_id == delivery_id)):
        return WebhookResult("ignored", "duplicate delivery")

    pr = repo_service.upsert_pull_request(
        db,
        repo,
        pr_data["number"],
        title=(pr_data.get("title") or "")[:500],
        author_login=(pr_data.get("user") or {}).get("login"),
        state=pr_data.get("state", "open"),
        head_sha=pr_data["head"]["sha"],
        base_sha=pr_data["base"]["sha"],
        head_ref=pr_data["head"].get("ref"),
        base_ref=pr_data["base"].get("ref"),
        html_url=pr_data.get("html_url"),
    )
    _cancel_superseded(db, pr)
    run = review_service.create_review_run(db, pr, ReviewTrigger.webhook, delivery_id)
    audit.record(
        db,
        "review.queued",
        actor_label="github",
        target_type="review_run",
        target_id=run.id,
        details={"repository": repo.full_name, "pr": pr.number, "action": action},
    )
    return WebhookResult("queued", f"{repo.full_name}#{pr.number}", str(run.id))


def _cancel_superseded(db: Session, pr: PullRequest) -> None:
    """A new push makes older queued runs for the same PR pointless."""
    db.execute(
        update(ReviewRun)
        .where(ReviewRun.pull_request_id == pr.id, ReviewRun.status == ReviewStatus.queued)
        .values(status=ReviewStatus.cancelled, error="superseded by a newer commit")
    )


def link_installations_to_user(db: Session, user: User) -> int:
    """Called after GitHub sign-in: claim installations this GitHub user made."""
    if not user.github_id:
        return 0
    rows = db.scalars(
        select(GitHubInstallation).where(
            GitHubInstallation.installed_by_github_id == user.github_id,
            GitHubInstallation.user_id.is_(None),
        )
    ).all()
    for inst in rows:
        inst.user_id = user.id
        db.execute(
            update(Repository)
            .where(Repository.installation_id == inst.id, Repository.owner_user_id.is_(None))
            .values(owner_user_id=user.id)
        )
    db.flush()
    return len(rows)
