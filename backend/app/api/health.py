"""Health endpoints.

/health/live  -> "is the Python process up?" (no dependencies checked)
/health/ready -> "can we reach PostgreSQL, pgvector and Redis?"
Load balancers and Docker health checks call these in Phase 10.
"""

import logging
from typing import Annotated

import psycopg
import redis
from fastapi import APIRouter, Depends, Response, status

from app.core.config import Settings, get_settings

router = APIRouter(prefix="/health", tags=["health"])
logger = logging.getLogger(__name__)


def check_postgres(settings: Settings) -> dict[str, str]:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
            row = conn.execute(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            ).fetchone()
        return {"status": "ok", "pgvector": row[0] if row else "missing"}
    except Exception as exc:  # report, never crash the health endpoint
        logger.warning("Postgres health check failed: %s", exc)
        return {"status": "error", "detail": type(exc).__name__}


def check_redis(settings: Settings) -> dict[str, str]:
    try:
        # socket_timeout stops a hung Redis from hanging this endpoint; `with` closes the pool.
        with redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=3, socket_timeout=3
        ) as client:
            client.ping()
        return {"status": "ok"}
    except Exception as exc:
        logger.warning("Redis health check failed: %s", exc)
        return {"status": "error", "detail": type(exc).__name__}


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(response: Response, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    checks = {"postgres": check_postgres(settings), "redis": check_redis(settings)}
    healthy = all(c["status"] == "ok" for c in checks.values()) and (
        checks["postgres"].get("pgvector") != "missing"
    )
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", "checks": checks}
