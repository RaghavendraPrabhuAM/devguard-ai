"""Rate limiting for expensive or abusable endpoints.

Fixed-window counters in Redis (shared by every API process), or in memory for tests.
A limit is identified by a name and a key: the client IP for anonymous endpoints (login,
register), the user id for signed-in ones (start review, search, publish).

If Redis is unreachable the limiter FAILS OPEN and logs a warning: an outage of the counter
store should not lock every user out. The health check already reports Redis as down.

Behind a reverse proxy, set TRUSTED_PROXY_HOPS so the client IP comes from X-Forwarded-For
(only the proxy can be trusted to write that header).
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Protocol

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class Backend(Protocol):
    def hit(self, key: str, window: int) -> int: ...


class MemoryBackend:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self.counts: dict[str, int] = {}
        self.lock = threading.Lock()

    def hit(self, key: str, window: int) -> int:
        bucket = f"{key}:{int(self.clock() // window)}"
        with self.lock:
            self.counts[bucket] = self.counts.get(bucket, 0) + 1
            return self.counts[bucket]


class RedisBackend:
    def __init__(self, url: str) -> None:
        import redis

        self.client = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    def hit(self, key: str, window: int) -> int:
        bucket = f"devguard:rl:{key}:{int(time.time() // window)}"
        pipe = self.client.pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, window + 5)
        count, _ = pipe.execute()
        return int(count)


@dataclass
class RateLimiter:
    backend: Backend
    enabled: bool = True

    def check(self, name: str, key: str, limit: int, window: int) -> None:
        if not self.enabled:
            return
        try:
            count = self.backend.hit(f"{name}:{key}", window)
        except Exception as exc:  # fail open, see module docstring
            logger.warning("Rate limiter unavailable (%s); allowing request", exc)
            return
        if count > limit:
            retry = window - int(time.time()) % window
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many requests, please slow down",
                headers={"Retry-After": str(retry)},
            )


@lru_cache
def _redis_limiter(url: str, enabled: bool) -> RateLimiter:
    return RateLimiter(RedisBackend(url), enabled)


def get_rate_limiter(settings: Annotated[Settings, Depends(get_settings)]) -> RateLimiter:
    return _redis_limiter(settings.redis_url, settings.rate_limit_enabled)


def client_ip(request: Request, trusted_hops: int) -> str:
    if trusted_hops > 0:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        forwarded = [p for p in forwarded if p]
        if len(forwarded) >= trusted_hops:
            return forwarded[-trusted_hops]
    return request.client.host if request.client else "unknown"


def limit_by_ip(name: str, limit: int, window: int):
    """Dependency: at most `limit` requests per `window` seconds from one client IP."""

    def dependency(
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    ) -> None:
        limiter.check(name, client_ip(request, settings.trusted_proxy_hops), limit, window)

    return Depends(dependency)


def limit_by_user(name: str, limit: int, window: int):
    """Dependency: at most `limit` requests per `window` seconds per signed-in user."""
    from app.api.deps import get_current_user  # avoid an import cycle

    def dependency(
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
        user=Depends(get_current_user),  # noqa: B008
    ) -> None:
        limiter.check(name, str(user.id), limit, window)

    return Depends(dependency)
