"""Celery tasks. Kept thin: they only call service functions, which are tested directly."""

import logging

from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="devguard.review_pull_request", bind=True, max_retries=2)
def review_pull_request(self, review_run_id: str) -> str:
    from app.services.review_runner import run_review

    status = run_review(review_run_id)
    logger.info("Review %s finished with status %s", review_run_id, status)
    return status


def enqueue_review(review_run_id: str) -> None:
    review_pull_request.delay(review_run_id)
