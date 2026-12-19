"""Celery application.

Start a worker:
  Linux/macOS/WSL:  celery -A app.workers.celery_app worker -l info
  Windows (native): celery -A app.workers.celery_app worker -l info --pool=solo
(Celery's default prefork pool doesn't work on Windows; `solo` runs one task at a time.)
"""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery("devguard", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],  # never pickle: a poisoned queue message can't run code
    result_serializer="json",
    result_expires=24 * 3600,
    task_acks_late=True,  # a task that crashes mid-way is redelivered, not lost
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # reviews are long; don't hoard tasks on one worker
    task_soft_time_limit=540,
    task_time_limit=600,
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=True,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
)
celery_app.autodiscover_tasks(["app.workers"])
