"""POST /api/v1/webhooks/github

Order of checks matters:
1. Reject oversized bodies (GitHub caps payloads at 25 MB; ours are far smaller).
2. Verify the HMAC signature over the raw bytes BEFORE parsing JSON.
3. Drop duplicate deliveries (GitHub retries; X-GitHub-Delivery is unique per delivery).
4. Handle the event, commit, then enqueue the Celery task, and return 202 quickly.
"""

import json
import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool

from app.api.deps import DbDep, SettingsDep
from app.core.ratelimit import limit_by_ip
from app.integrations.github import verify_signature
from app.services.webhooks import handle_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_BODY_BYTES = 5 * 1024 * 1024


def get_review_enqueuer() -> Callable[[str], None]:
    from app.workers.tasks import enqueue_review

    return enqueue_review


@router.post(
    "/github",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[limit_by_ip("webhook", 600, 60)],
)
async def github_webhook(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    enqueue: Annotated[Callable[[str], None], Depends(get_review_enqueuer)],
    x_github_event: Annotated[str, Header()],
    x_github_delivery: Annotated[str, Header(max_length=64)],
    x_hub_signature_256: Annotated[str | None, Header()] = None,
):
    if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Payload too large")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Payload too large")

    secret = settings.github_webhook_secret
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook secret not configured")
    if not verify_signature(secret.get_secret_value(), body, x_hub_signature_256):
        logger.warning("Rejected webhook %s: bad signature", x_github_delivery)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")

    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON") from None

    def _process():
        # Sync DB work runs in a thread so it never blocks the event loop.
        res = handle_event(db, x_github_event, x_github_delivery, payload)
        db.commit()  # the run must exist in the DB before the worker looks for it
        return res

    result = await run_in_threadpool(_process)
    if result.review_run_id:
        enqueue(result.review_run_id)
    return {"status": result.status, "detail": result.detail, "review_run_id": result.review_run_id}
