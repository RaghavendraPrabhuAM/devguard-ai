"""GitHub App authentication.

A GitHub App proves who it is with a short JWT signed by its private key (RS256, max 10 min).
It trades that JWT for an *installation token* scoped to one installation's repositories,
valid for 1 hour. We cache installation tokens in memory until 5 minutes before expiry.
No long-lived GitHub token is ever stored in the database.
"""

import threading
import time
from dataclasses import dataclass

import jwt

from app.core.config import Settings


class GitHubAppNotConfigured(RuntimeError):
    pass


def create_app_jwt(settings: Settings, now: int | None = None) -> str:
    pem = settings.github_private_key_pem()
    if not settings.github_app_id or not pem:
        raise GitHubAppNotConfigured("GITHUB_APP_ID and a private key are required")
    now = now or int(time.time())
    payload = {
        "iat": now - 60,  # allow for clock drift, as GitHub recommends
        "exp": now + 9 * 60,
        "iss": settings.github_app_id,
    }
    return jwt.encode(payload, pem, algorithm="RS256")


@dataclass
class _CachedToken:
    token: str
    expires_at: float


class InstallationTokenCache:
    def __init__(self) -> None:
        self._tokens: dict[int, _CachedToken] = {}
        self._lock = threading.Lock()

    def get(self, installation_id: int) -> str | None:
        with self._lock:
            cached = self._tokens.get(installation_id)
            if cached and cached.expires_at - 300 > time.time():
                return cached.token
            return None

    def put(self, installation_id: int, token: str, expires_at: float) -> None:
        with self._lock:
            self._tokens[installation_id] = _CachedToken(token, expires_at)


token_cache = InstallationTokenCache()
