"""Phase 1 tests.

Unit tests patch the dependency checks so they pass without Docker.
The test marked `integration` talks to the real PostgreSQL and Redis containers.
"""

import pytest

from app.api import health


def test_root(client):
    body = client.get("/").json()
    assert body["name"] == "DevGuard AI"
    assert body["docs"] == "/docs"


def test_live(client):
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_when_all_dependencies_ok(client, monkeypatch):
    monkeypatch.setattr(health, "check_postgres", lambda s: {"status": "ok", "pgvector": "0.8.1"})
    monkeypatch.setattr(health, "check_redis", lambda s: {"status": "ok"})
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_ready_returns_503_when_redis_down(client, monkeypatch):
    monkeypatch.setattr(health, "check_postgres", lambda s: {"status": "ok", "pgvector": "0.8.1"})
    monkeypatch.setattr(
        health, "check_redis", lambda s: {"status": "error", "detail": "ConnectionError"}
    )
    resp = client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"


def test_ready_returns_503_when_pgvector_missing(client, monkeypatch):
    monkeypatch.setattr(health, "check_postgres", lambda s: {"status": "ok", "pgvector": "missing"})
    monkeypatch.setattr(health, "check_redis", lambda s: {"status": "ok"})
    assert client.get("/health/ready").status_code == 503


def test_secrets_are_hidden_in_repr():
    from app.core.config import Settings

    s = Settings(secret_key="super-secret-value")
    assert "super-secret-value" not in repr(s)


@pytest.mark.integration
def test_ready_against_real_services(client):
    """Run with: pytest -m integration (needs `docker compose up -d`)."""
    resp = client.get("/health/ready")
    assert resp.status_code == 200, resp.json()
    assert resp.json()["checks"]["postgres"]["pgvector"] != "missing"
