"""Runs one review: called by the Celery task, or directly in tests.

Phase 3: load the run, fetch the PR context from GitHub, store a summary.
Phases 4-6 plug scanners, agents and the LangGraph workflow into `analyse`.
"""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_sessionmaker
from app.integrations.github import GitHubClient, GitHubError
from app.models import Repository, ReviewRun, ReviewStatus
from app.services import audit
from app.services import reviews as review_service
from app.services.github_access import client_for_repository
from app.services.pr_context import PRContext, fetch_pr_context

logger = logging.getLogger(__name__)

ClientFactory = Callable[[Settings, Repository], GitHubClient]


def run_review(
    review_run_id: str | uuid.UUID,
    session_factory: Callable[[], Session] | None = None,
    client_factory: ClientFactory | None = None,
    settings: Settings | None = None,
) -> str:
    settings = settings or get_settings()
    session_factory = session_factory or get_sessionmaker()
    client_factory = client_factory or client_for_repository

    with session_factory() as db:
        run = db.get(ReviewRun, uuid.UUID(str(review_run_id)))
        if run is None:
            logger.warning("Review run %s not found", review_run_id)
            return "missing"
        if run.status != ReviewStatus.queued:
            return run.status.value  # already handled (duplicate delivery or retry)
        pr = run.pull_request
        repo = pr.repository
        review_service.mark_run(db, run, ReviewStatus.running)
        run.current_step = "fetch_context"
        db.commit()

        try:
            with client_factory(settings, repo) as client:
                ctx = fetch_pr_context(client, settings, repo.full_name, pr.number)
            _update_pr(pr, ctx)
            run.head_sha = ctx.head_sha
            analyse(db, run, ctx, settings)
            review_service.mark_run(db, run, ReviewStatus.completed)
            run.current_step = "done"
        except GitHubError as exc:
            db.rollback()
            review_service.mark_run(db, run, ReviewStatus.failed, error=str(exc))
        except Exception as exc:  # the run must never stay "running" forever
            logger.exception("Review %s crashed", run.id)
            db.rollback()
            review_service.mark_run(db, run, ReviewStatus.failed, error=type(exc).__name__)
        audit.record(
            db,
            f"review.{run.status.value}",
            actor_label="worker",
            target_type="review_run",
            target_id=run.id,
            details={"repository": repo.full_name, "pr": pr.number},
        )
        db.commit()
        return run.status.value


def analyse(db: Session, run: ReviewRun, ctx: PRContext, settings: Settings) -> None:
    """Phase 4: fetch summary + static analysis. Replaced by the LangGraph workflow (Phase 6)."""
    from app.scanners import run_static_analysis

    run.current_step = "run_scanners"
    db.commit()
    static = run_static_analysis(ctx.reviewable_files, settings)
    run.summary = {
        "scanner_runs": [r.model_dump() for r in static.runs],
        "scanner_findings": [f.model_dump(mode="json") for f in static.findings[:200]],
        "functions_parsed": sum(len(s.functions) for s in static.structures),
        "duplicate_blocks": len(static.duplicates),
        "files_fetched": len(ctx.files),
        "reviewable_files": [f.path for f in ctx.reviewable_files],
        "skipped_files": ctx.skipped,
        "languages": sorted({f.language for f in ctx.files if f.language}),
        "lines_added": sum(f.additions for f in ctx.files),
    }


def _update_pr(pr, ctx: PRContext) -> None:
    pr.title = ctx.title[:500]
    pr.author_login = ctx.author
    pr.head_sha = ctx.head_sha
    pr.base_sha = ctx.base_sha
    pr.head_ref = ctx.head_ref
    pr.base_ref = ctx.base_ref
    pr.html_url = ctx.html_url
