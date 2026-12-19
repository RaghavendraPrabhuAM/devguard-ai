"""Small GitHub REST client.

Only the calls DevGuard needs. Every call:
- sends the API version header and a User-Agent (GitHub rejects requests without one);
- retries 429, 5xx and secondary-rate-limit 403s with exponential backoff (+ Retry-After);
- never logs tokens or response bodies.

The App's permissions are the guard rail: contents:read, metadata:read, pull_requests:write.
The client itself exposes no method that could push code or change repository settings.
"""

import base64
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx2 as httpx

from app.core.config import Settings
from app.integrations.github.auth import create_app_jwt, token_cache

logger = logging.getLogger(__name__)

API_VERSION = "2022-11-28"
USER_AGENT = "DevGuard-AI"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class GitHubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"GitHub API {status}: {message}")
        self.status = status


@dataclass
class PullRequestFile:
    filename: str
    status: str  # added, modified, removed, renamed, ...
    additions: int
    deletions: int
    patch: str | None
    previous_filename: str | None = None


class GitHubClient:
    def __init__(
        self,
        settings: Settings,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._settings = settings
        self._http = httpx.Client(
            base_url=settings.github_api_url,
            headers=headers,
            timeout=httpx.Timeout(20.0, connect=5.0),
            transport=transport,
        )
        self._max_retries = max_retries
        self._sleep = sleep

    # ------------------------------------------------------------------ plumbing
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt == self._max_retries:
                    raise GitHubError(0, type(exc).__name__) from exc
                self._backoff(attempt, None)
                continue
            if self._should_retry(resp) and attempt < self._max_retries:
                self._backoff(attempt, resp)
                continue
            if resp.status_code >= 400:
                message = _safe_message(resp)
                raise GitHubError(resp.status_code, message)
            return resp
        raise GitHubError(0, "unreachable")  # pragma: no cover

    @staticmethod
    def _should_retry(resp: httpx.Response) -> bool:
        if resp.status_code in RETRY_STATUSES:
            return True
        # Secondary rate limits come back as 403 with a Retry-After or remaining=0.
        return resp.status_code == 403 and (
            "retry-after" in resp.headers or resp.headers.get("x-ratelimit-remaining") == "0"
        )

    def _backoff(self, attempt: int, resp: httpx.Response | None) -> None:
        delay = min(2**attempt, 30) + random.uniform(0, 0.5)  # noqa: S311  jitter, not crypto
        if resp is not None and resp.headers.get("retry-after", "").isdigit():
            delay = min(int(resp.headers["retry-after"]), 60)
        logger.info("GitHub request retry %d in %.1fs", attempt + 1, delay)
        self._sleep(delay)

    def _paginate(self, url: str, params: dict[str, Any] | None = None, limit: int = 300):
        params = {"per_page": 100, **(params or {})}
        items: list[dict[str, Any]] = []
        next_url: str | None = url
        while next_url and len(items) < limit:
            resp = self._request("GET", next_url, params=params if next_url == url else None)
            items.extend(resp.json())
            next_url = resp.links.get("next", {}).get("url")
        return items[:limit]

    # ------------------------------------------------------------------ app auth
    @classmethod
    def for_installation(cls, settings: Settings, installation_id: int, **kwargs) -> "GitHubClient":
        token = token_cache.get(installation_id)
        if token is None:
            with cls(settings, token=create_app_jwt(settings), **kwargs) as app_client:
                data = app_client._request(
                    "POST", f"/app/installations/{installation_id}/access_tokens"
                ).json()
            token = data["token"]
            expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
            token_cache.put(installation_id, token, expires.timestamp())
        return cls(settings, token=token, **kwargs)

    @classmethod
    def for_public_access(cls, settings: Settings, **kwargs) -> "GitHubClient":
        """Unauthenticated (60 req/h) or GITHUB_TOKEN. Works only for public repositories."""
        token = settings.github_token.get_secret_value() if settings.github_token else None
        return cls(settings, token=token, **kwargs)

    # ------------------------------------------------------------------ pull requests
    def get_pull_request(self, full_name: str, number: int) -> dict[str, Any]:
        return self._request("GET", f"/repos/{_repo(full_name)}/pulls/{int(number)}").json()

    def list_pull_request_files(
        self, full_name: str, number: int, limit: int = 300
    ) -> list[PullRequestFile]:
        raw = self._paginate(f"/repos/{_repo(full_name)}/pulls/{int(number)}/files", limit=limit)
        return [
            PullRequestFile(
                filename=f["filename"],
                status=f["status"],
                additions=f.get("additions", 0),
                deletions=f.get("deletions", 0),
                patch=f.get("patch"),
                previous_filename=f.get("previous_filename"),
            )
            for f in raw
        ]

    def get_file_content(self, full_name: str, path: str, ref: str) -> bytes | None:
        """File bytes at a commit, or None if it is missing or too large for this API."""
        try:
            data = self._request(
                "GET",
                f"/repos/{_repo(full_name)}/contents/{quote(path)}",
                params={"ref": ref},
            ).json()
        except GitHubError as exc:
            if exc.status == 404:
                return None
            raise
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            return None  # directory, symlink, submodule, or >1 MB file
        return base64.b64decode(data["content"])

    def create_review(
        self,
        full_name: str,
        number: int,
        commit_id: str,
        body: str,
        comments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Post ONE review with inline comments. event=COMMENT: never approves or blocks."""
        payload = {"commit_id": commit_id, "body": body, "event": "COMMENT", "comments": comments}
        return self._request(
            "POST", f"/repos/{_repo(full_name)}/pulls/{int(number)}/reviews", json=payload
        ).json()

    # ------------------------------------------------------------------ installations
    def list_installation_repositories(self) -> list[dict[str, Any]]:
        resp = self._request("GET", "/installation/repositories", params={"per_page": 100})
        return resp.json().get("repositories", [])

    # ------------------------------------------------------------------ OAuth (user)
    def get_authenticated_user(self) -> dict[str, Any]:
        return self._request("GET", "/user").json()

    def get_primary_email(self) -> str | None:
        try:
            emails = self._request("GET", "/user/emails").json()
        except GitHubError:
            return None
        for e in emails:
            if e.get("primary") and e.get("verified"):
                return e["email"]
        return None


def exchange_oauth_code(
    settings: Settings, code: str, transport: httpx.BaseTransport | None = None
) -> str:
    """Trade the ?code= from GitHub's redirect for a user access token."""
    if not settings.github_oauth_configured:
        raise GitHubError(0, "GitHub OAuth is not configured")
    with httpx.Client(timeout=15.0, transport=transport) as http:
        resp = http.post(
            "https://github.com/login/oauth/access_token",
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret.get_secret_value(),
                "code": code,
            },
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        )
    data = resp.json() if resp.status_code == 200 else {}
    token = data.get("access_token")
    if not token:
        raise GitHubError(resp.status_code, data.get("error", "OAuth code exchange failed"))
    return token


def _repo(full_name: str) -> str:
    owner, _, name = full_name.partition("/")
    if not owner or not name or "/" in name:
        raise ValueError(f"invalid repository name: {full_name!r}")
    return f"{quote(owner, safe='')}/{quote(name, safe='')}"


def _safe_message(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("message", ""))[:200]
    except ValueError:
        return resp.reason_phrase
