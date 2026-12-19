"""Phase 2 database and API tests. Run with: pytest -m integration"""

import pytest
from sqlalchemy import select

from app.models import (
    AuditLog,
    Finding,
    FindingCategory,
    FindingStatus,
    RagChunk,
    RagDocument,
    ReviewStatus,
    Severity,
    TestSuggestion,
    User,
)
from app.services import repositories as repo_service
from app.services import reviews as review_service
from app.services import users as user_service

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------- auth
def test_register_login_me(api):
    reg = api.post(
        "/api/v1/auth/register",
        json={"email": "Bob@Example.com", "password": "a-long-password-123", "name": "Bob"},
    )
    assert reg.status_code == 201
    login = api.post(
        "/api/v1/auth/login", json={"email": "bob@example.com", "password": "a-long-password-123"}
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    me = api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "bob@example.com"  # stored lower-case
    assert "hashed_password" not in body  # internal columns never leak


def test_duplicate_email_conflict(api, auth_headers):
    resp = api.post(
        "/api/v1/auth/register",
        json={"email": "ALICE@example.com", "password": "another-long-password"},
    )
    assert resp.status_code == 409


def test_short_password_rejected(api):
    resp = api.post("/api/v1/auth/register", json={"email": "c@example.com", "password": "short"})
    assert resp.status_code == 422


def test_wrong_password_and_unknown_user_look_the_same(api, auth_headers, db):
    wrong = api.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": "nope-nope-nope"}
    )
    unknown = api.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "nope-nope-nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    actions = db.scalars(select(AuditLog.action)).all()
    assert actions.count("user.login_failed") == 2


# ---------------------------------------------------------------- repositories
def test_repository_crud_and_isolation(api, auth_headers):
    created = api.post(
        "/api/v1/repositories", json={"full_name": "acme/shop"}, headers=auth_headers
    )
    assert created.status_code == 201
    repo_id = created.json()["id"]

    assert (
        api.post(
            "/api/v1/repositories", json={"full_name": "ACME/shop"}, headers=auth_headers
        ).status_code
        == 409
    )
    listed = api.get("/api/v1/repositories", headers=auth_headers).json()
    assert [r["full_name"] for r in listed] == ["acme/shop"]

    patched = api.patch(
        f"/api/v1/repositories/{repo_id}", json={"auto_review": False}, headers=auth_headers
    )
    assert patched.json()["auto_review"] is False

    # Another user can't see or change it, and gets 404 (not 403) so ids can't be probed.
    other = api.post(
        "/api/v1/auth/register", json={"email": "eve@example.com", "password": "eve-long-password"}
    ).json()["access_token"]
    eve = {"Authorization": f"Bearer {other}"}
    assert api.get(f"/api/v1/repositories/{repo_id}", headers=eve).status_code == 404
    assert api.get("/api/v1/repositories", headers=eve).json() == []


def test_invalid_repo_name_rejected(api, auth_headers):
    resp = api.post(
        "/api/v1/repositories", json={"full_name": "../../etc/passwd"}, headers=auth_headers
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------- reviews and findings
def _seed_review(db, user: User):
    repo = repo_service.create_repository(db, user, "acme/api")
    pr = repo_service.upsert_pull_request(db, repo, 7, title="Add login", head_sha="abc123")
    run = review_service.create_review_run(db, pr)
    finding = Finding(
        review_run_id=run.id,
        agent="security",
        category=FindingCategory.security,
        severity=Severity.high,
        title="SQL injection",
        description="User input is concatenated into SQL.",
        file_path="app/db.py",
        start_line=10,
        end_line=12,
        cwe_id="CWE-89",
        evidence={"scanner": "bandit", "rule": "B608"},
        confidence=0.9,
    )
    db.add_all(
        [
            finding,
            TestSuggestion(
                review_run_id=run.id, file_path="app/db.py", test_code="def test(): ..."
            ),
        ]
    )
    review_service.mark_run(db, run, ReviewStatus.completed)
    db.flush()
    return repo, pr, run, finding


def test_review_detail_and_finding_status(api, auth_headers, db):
    user = user_service.get_user_by_email(db, "alice@example.com")
    _, pr, run, finding = _seed_review(db, user)

    page = api.get("/api/v1/reviews", headers=auth_headers).json()
    assert page["total"] == 1 and page["items"][0]["status"] == "completed"

    detail = api.get(f"/api/v1/reviews/{run.id}", headers=auth_headers).json()
    assert detail["findings"][0]["cwe_id"] == "CWE-89"
    assert detail["findings"][0]["evidence"]["rule"] == "B608"
    assert len(detail["test_suggestions"]) == 1

    resp = api.patch(
        f"/api/v1/findings/{finding.id}", json={"status": "dismissed"}, headers=auth_headers
    )
    assert resp.status_code == 200 and resp.json()["status"] == "dismissed"
    # "published" can only be set by the publish flow
    resp = api.patch(
        f"/api/v1/findings/{finding.id}", json={"status": "published"}, headers=auth_headers
    )
    assert resp.status_code == 422

    logs = api.get("/api/v1/audit-logs", headers=auth_headers).json()
    assert any(entry["action"] == "finding.status" for entry in logs)


def test_published_finding_is_locked(db):
    user = user_service.create_user(db, "z@example.com", "zzzzzzzzzzzz")
    *_, finding = _seed_review(db, user)
    finding.status = FindingStatus.published
    with pytest.raises(ValueError):
        review_service.set_finding_status(db, finding, FindingStatus.dismissed)


def test_cascade_delete_removes_children(db):
    user = user_service.create_user(db, "y@example.com", "yyyyyyyyyyyy")
    repo, _, run, _ = _seed_review(db, user)
    db.delete(repo)
    db.flush()
    assert db.scalar(select(Finding).where(Finding.review_run_id == run.id)) is None


def test_pgvector_column_and_cosine_search(db):
    doc = RagDocument(source="test", title="SQLi", content_hash="h1")
    db.add(doc)
    db.flush()
    a = [1.0] + [0.0] * 767
    b = [0.0, 1.0] + [0.0] * 766
    db.add_all(
        [
            RagChunk(document_id=doc.id, chunk_index=0, content="A", embedding=a),
            RagChunk(document_id=doc.id, chunk_index=1, content="B", embedding=b),
        ]
    )
    db.flush()
    nearest = db.scalar(select(RagChunk).order_by(RagChunk.embedding.cosine_distance(a)).limit(1))
    assert nearest.content == "A"
