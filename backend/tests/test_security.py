"""Unit tests for password hashing, JWTs and settings validation (no database needed)."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    TOKEN_TYPE_OAUTH_STATE,
    InvalidTokenError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)

SETTINGS = Settings(secret_key="unit-test-secret-key-that-is-long-enough-123")


def test_password_hash_roundtrip():
    hashed = hash_password("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct horse battery", hashed)
    assert not verify_password("wrong password", hashed)


def test_verify_password_with_no_hash_is_false():
    assert verify_password("anything", None) is False


def test_token_roundtrip():
    token = create_token(SETTINGS, "user-123")
    payload = decode_token(SETTINGS, token)
    assert payload["sub"] == "user-123"
    assert payload["type"] == "access"


def test_expired_token_rejected():
    token = create_token(SETTINGS, "u", expires_minutes=1)
    payload = jwt.decode(token, options={"verify_signature": False})
    payload["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    expired = jwt.encode(payload, SETTINGS.secret_key.get_secret_value(), algorithm="HS256")
    with pytest.raises(InvalidTokenError):
        decode_token(SETTINGS, expired)


def test_token_signed_with_other_key_rejected():
    other = Settings(secret_key="another-secret-key-that-is-long-enough-456")
    with pytest.raises(InvalidTokenError):
        decode_token(SETTINGS, create_token(other, "u"))


def test_alg_none_token_rejected():
    forged = jwt.encode(
        {"sub": "u", "type": "access", "iat": 0, "exp": 9999999999}, key=None, algorithm="none"
    )
    with pytest.raises(InvalidTokenError):
        decode_token(SETTINGS, forged)


def test_token_type_is_enforced():
    state = create_token(SETTINGS, "u", token_type=TOKEN_TYPE_OAUTH_STATE)
    with pytest.raises(InvalidTokenError):
        decode_token(SETTINGS, state)  # an OAuth state token is not an access token


def test_production_refuses_default_secret():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(environment="production", secret_key="change-me-in-dotenv")
    Settings(environment="production", secret_key="x" * 40)  # long random key is fine


def test_sqlalchemy_url_uses_psycopg_driver():
    s = Settings(database_url="postgresql://u:p@127.0.0.1:5432/db")
    assert s.sqlalchemy_database_url == "postgresql+psycopg://u:p@127.0.0.1:5432/db"


def test_protected_endpoint_requires_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401
