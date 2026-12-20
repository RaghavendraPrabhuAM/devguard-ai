"""Shared test fixtures.

Unit tests use `client` and need nothing running.

Database tests (marked `integration`) use a separate database, `<name>_test`, on the same
PostgreSQL server. It is created and migrated once per test session with Alembic (so the
migrations themselves are tested). Each test runs inside a transaction that is rolled back,
so tests never see each other's data and the database never needs cleaning.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(autouse=True)
def _no_real_llm(monkeypatch):
    """Tests never call Gemini, even when a real GEMINI_API_KEY is in .env: they would be slow,
    cost quota and give different answers each run. Tests that need an LLM pass a fake one."""
    import app.agents as agents_pkg
    import app.api.v1.guidelines as guidelines_api
    import app.mcp_server as mcp_server
    import app.rag.retriever as retriever
    from app.rag.embeddings import HashingEmbedder

    monkeypatch.setattr(agents_pkg, "build_llm", lambda settings: None)
    for module in (retriever, mcp_server, guidelines_api):  # embeddings too: offline hashing
        monkeypatch.setattr(module, "build_embedder", lambda settings: HashingEmbedder())


@pytest.fixture(autouse=True)
def memory_rate_limiter(monkeypatch):
    """A fresh in-memory rate limiter per test (no Redis needed, no counts leak between tests)."""
    from app.core import ratelimit

    limiter = ratelimit.RateLimiter(ratelimit.MemoryBackend())
    monkeypatch.setattr(ratelimit, "_redis_limiter", lambda url, enabled: limiter)
    return limiter


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


# ---------------------------------------------------------------- database fixtures
def _test_db_url() -> str:
    import os

    from app.core.config import get_settings

    if os.environ.get("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    base, _, name = get_settings().database_url.rpartition("/")
    return f"{base}/{name.split('?')[0]}_test"


@pytest.fixture(scope="session")
def db_engine():
    import psycopg
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    url = _test_db_url()
    base, _, db_name = url.rpartition("/")
    # Create the test database if it doesn't exist (connect to the default "postgres" db).
    with psycopg.connect(f"{base}/postgres", autocommit=True, connect_timeout=3) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{db_name}"')

    cfg = Config("alembic.ini")
    cfg.cmd_opts = type("o", (), {"x": [f"db_url={url}"]})()
    command.downgrade(cfg, "base")  # start from empty, so a broken downgrade fails loudly
    command.upgrade(cfg, "head")

    engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))
    yield engine
    engine.dispose()


@pytest.fixture
def db(db_engine) -> Iterator:
    from sqlalchemy.orm import Session

    connection = db_engine.connect()
    outer = connection.begin()
    # Code under test may call commit(); with this mode that only releases a SAVEPOINT,
    # and the outer transaction is still rolled back at the end of the test.
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def api(db) -> TestClient:
    """A TestClient whose requests use the rolled-back test session."""
    from app.database.session import get_db

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


@pytest.fixture
def auth_headers(api) -> dict[str, str]:
    resp = api.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "correct horse battery"},
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}
