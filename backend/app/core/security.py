"""Password hashing and JWT access tokens.

- Passwords are hashed with Argon2id (pwdlib), the current OWASP recommendation.
- Access tokens are short-lived HS256 JWTs signed with SECRET_KEY. They carry only the user id
  (`sub`), issued-at, expiry and a token type. No personal data goes in the token.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings

_password_hash = PasswordHash.recommended()
# Hash of a random string, used so login takes the same time when the user doesn't exist.
_DUMMY_HASH = _password_hash.hash(uuid.uuid4().hex)

TOKEN_TYPE_ACCESS = "access"  # noqa: S105  token type label, not a secret
TOKEN_TYPE_OAUTH_STATE = "oauth_state"  # noqa: S105


class InvalidTokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        _password_hash.verify(password, _DUMMY_HASH)  # constant-ish time on unknown users
        return False
    return _password_hash.verify(password, hashed)


def create_token(
    settings: Settings,
    subject: str,
    token_type: str = TOKEN_TYPE_ACCESS,
    expires_minutes: int | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    minutes = expires_minutes or settings.access_token_expire_minutes
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "jti": uuid.uuid4().hex,
        **(extra or {}),
    }
    return jwt.encode(
        payload, settings.secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )


def decode_token(settings: Settings, token: str, token_type: str = TOKEN_TYPE_ACCESS) -> dict:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],  # explicit list blocks the "alg: none" attack
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(type(exc).__name__) from exc
    if payload.get("type") != token_type:
        raise InvalidTokenError("wrong token type")
    return payload
