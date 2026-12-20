"""Phase 3 integration tests: webhooks -> DB -> queue -> worker, OAuth, manual review."""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from app.api.v1.webhooks import get_review_enqueuer
from app.core.config import Settings, get_settings
from app.models import GitHubInstallation, Repository, ReviewRun, ReviewStatus, User
from app.services import repositories as repo_service
from app.services import users as user_service
from app.services.review_runner import run_review
from tests.github_fakes import WEBHOOK_SECRET, FakeGitHub, pr_payload, signed_headers

pytestmark = pytest.mark.integration

SETTINGS = Settings(
    secret_key="x" * 40,
    github_webhook_secret=WEBHOOK_SECRET,
    github_client_id="cid",
    github_client_secret="csecret",
    scanner_mode="local",
)


@pytest.fixture
def queued(api):
    """Capture enqueued run ids instead of sending them to Redis."""
    ids: list[str] = []
    api.app.dependency_overrides[get_review_enqueuer] = lambda: ids.append
    api.app.dependency_overrides[get_settings] = lambda: SETTINGS
    return ids


def _post(api, event: str, payload: dict, delivery: str):
    body = json.dumps(payload).encode()
    return api.post(
        "/api/v1/webhooks/github", content=body, headers=signed_headers(event, body, delivery)
    )


def _install(api, sender_id: int = 4242):
    payload = {
        "action": "created",
        "installation": {"id": 111, "account": {"login": "acme", "type": "Organization"}},
        "repositories": [{"id": 9001, "full_name": "acme/shop", "private": True}],
        "sender": {"id": sender_id, "login": "octo"},
    }
    return _post(api, "installation", payload, "inst-1")


def _pr_event(action="opened", delivery="d-1", **kw):
    return {
        "action": action,
        "pull_request": pr_payload(**kw),
        "repository": {"full_name": "acme/shop"},
        "installation": {"id": 111},
    }


def test_installation_creates_repositories(api, queued, db):
    assert _install(api).json()["status"] == "ok"
    repo = db.scalar(select(Repository).where(Repository.full_name == "acme/shop"))
    assert repo.private and repo.github_repo_id == 9001
    assert repo.installation.installation_id == 111


def test_pull_request_opened_queues_review(api, queued, db):
    _install(api)
    resp = _post(api, "pull_request", _pr_event(), "pr-1")
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued" and queued == [body["review_run_id"]]
    run = db.get(ReviewRun, __import__("uuid").UUID(body["review_run_id"]))
    assert run.status == ReviewStatus.queued and run.delivery_id == "pr-1"


def test_duplicate_delivery_is_ignored(api, queued):
    _install(api)
    _post(api, "pull_request", _pr_event(), "same-id")
    again = _post(api, "pull_request", _pr_event(), "same-id")
    assert again.json()["detail"] == "duplicate delivery"
    assert len(queued) == 1


def test_new_push_cancels_older_queued_run(api, queued, db):
    _install(api)
    first = _post(api, "pull_request", _pr_event(), "p1").json()["review_run_id"]
    _post(api, "pull_request", _pr_event("synchronize", sha="c" * 40), "p2")
    old = db.scalar(select(ReviewRun).where(ReviewRun.delivery_id == "p1"))
    assert str(old.id) == first and old.status == ReviewStatus.cancelled


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (_pr_event(draft=True), "draft PR (reviewed when marked ready)"),
        (_pr_event(action="closed"), "action 'closed'"),
        ({**_pr_event(), "repository": {"full_name": "other/repo"}}, "repository not connected"),
    ],
)
def test_ignored_pull_request_events(api, queued, event, expected):
    _install(api)
    assert _post(api, "pull_request", event, "x").json()["detail"] == expected
    assert queued == []


def test_auto_review_off_is_respected(api, queued, db):
    _install(api)
    repo_service.get_repository_by_full_name(db, "acme/shop").auto_review = False
    db.flush()
    assert _post(api, "pull_request", _pr_event(), "y").json()["status"] == "ignored"


def test_installation_deleted_deactivates_repos(api, queued, db):
    _install(api)
    payload = {"action": "deleted", "installation": {"id": 111, "account": {"login": "acme"}}}
    _post(api, "installation", payload, "inst-del")
    assert repo_service.get_repository_by_full_name(db, "acme/shop").is_active is False
    assert db.scalar(select(GitHubInstallation)) is None


# ---------------------------------------------------------------- worker
def test_worker_fetches_context_and_completes(api, queued, db):
    _install(api)
    run_id = _post(api, "pull_request", _pr_event(), "w1").json()["review_run_id"]
    fake = FakeGitHub()
    status = run_review(run_id, session_factory=lambda: db, client_factory=fake.client_factory(),
                        settings=SETTINGS, checkpointer=InMemorySaver())  # fmt: skip
    assert status == "completed"
    run = db.scalar(select(ReviewRun).where(ReviewRun.delivery_id == "w1"))
    assert run.summary["files_reviewed"] == ["app/users.py"]
    assert run.summary["scanner_hits"] >= 1
    # the fake PR adds a SQL injection: a verified finding backed by the scanner
    assert any(f.cwe_id == "CWE-89" and f.scanner_rule_id for f in run.findings)
    assert run.current_step == "done" and run.report_markdown
    assert run.started_at and run.completed_at
    # running it again is a no-op (idempotent on redelivery)
    assert run_review(run_id, session_factory=lambda: db, client_factory=fake.client_factory(),
                      settings=SETTINGS, checkpointer=InMemorySaver()) == "completed"  # fmt: skip


def test_worker_marks_run_failed_on_github_error(api, queued, db):
    _install(api)
    run_id = _post(api, "pull_request", _pr_event(), "w2").json()["review_run_id"]
    fake = FakeGitHub()
    fake.fail_next = [403]
    status = run_review(run_id, session_factory=lambda: db, client_factory=fake.client_factory(),
                        settings=SETTINGS, checkpointer=InMemorySaver())  # fmt: skip
    assert status == "failed"
    run = db.scalar(select(ReviewRun).where(ReviewRun.delivery_id == "w2"))
    assert "403" in run.error


# ---------------------------------------------------------------- OAuth
def test_github_oauth_flow_links_installation(api, queued, db, monkeypatch):
    _install(api, sender_id=4242)  # installed before the user ever signed in
    fake = FakeGitHub()
    from app.api.v1 import github as gh_api
    from app.integrations.github import GitHubClient

    monkeypatch.setattr(gh_api, "exchange_oauth_code", lambda s, code: "gho_user")
    monkeypatch.setattr(
        gh_api,
        "GitHubClient",
        lambda settings, token: GitHubClient(settings, token=token, transport=fake.transport()),
    )

    login = api.get("/api/v1/auth/github/login", follow_redirects=False)
    assert login.status_code == 307
    assert login.headers["location"].startswith("https://github.com/login/oauth/authorize")
    state = login.headers["location"].split("state=")[1].split("&")[0]

    assert api.cookies.get("dg_oauth_nonce")  # set by /login, sent back automatically
    cb = api.get(f"/api/v1/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.headers["location"].startswith("http://localhost:3000/auth/callback#token=")
    user = db.scalar(select(User).where(User.github_id == 4242))
    assert user.email == "octo@example.com" and user.github_login == "octo"
    assert repo_service.get_repository_by_full_name(db, "acme/shop").owner_user_id == user.id


def test_oauth_callback_rejects_missing_nonce_cookie(api, queued):
    login = api.get("/api/v1/auth/github/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1].split("&")[0]
    api.cookies.clear()
    cb = api.get(f"/api/v1/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.headers["location"].endswith("/login?error=github")


# ---------------------------------------------------------------- manual review
def test_manual_review_for_public_repo(api, queued, auth_headers, db, monkeypatch):
    user = user_service.get_user_by_email(db, "alice@example.com")
    repo = repo_service.create_repository(db, user, "acme/shop")
    fake = FakeGitHub()
    from app.api.v1 import github as gh_api

    monkeypatch.setattr(gh_api, "client_for_repository", fake.client_factory())
    resp = api.post(f"/api/v1/repositories/{repo.id}/pulls/7/reviews", headers=auth_headers)
    assert resp.status_code == 202 and resp.json()["trigger"] == "manual"
    assert queued == [resp.json()["id"]]
    missing = api.post(f"/api/v1/repositories/{repo.id}/pulls/999/reviews", headers=auth_headers)
    assert missing.status_code == 404
