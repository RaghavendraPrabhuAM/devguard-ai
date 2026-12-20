"""Review runs, findings and test suggestions."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Finding,
    FindingStatus,
    PullRequest,
    Repository,
    ReviewRun,
    ReviewStatus,
    ReviewTrigger,
    User,
)


def create_review_run(
    db: Session,
    pr: PullRequest,
    trigger: ReviewTrigger = ReviewTrigger.manual,
    delivery_id: str | None = None,
) -> ReviewRun:
    run = ReviewRun(
        pull_request_id=pr.id,
        head_sha=pr.head_sha,
        trigger=trigger,
        delivery_id=delivery_id,
        status=ReviewStatus.queued,
        summary={},
    )
    db.add(run)
    db.flush()
    return run


def _user_runs_query(user: User):
    return (
        select(ReviewRun)
        .join(PullRequest, ReviewRun.pull_request_id == PullRequest.id)
        .join(Repository, PullRequest.repository_id == Repository.id)
        .where(Repository.owner_user_id == user.id)
    )


def list_review_runs(
    db: Session,
    user: User,
    pull_request_id: uuid.UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ReviewRun], int]:
    stmt = _user_runs_query(user)
    if pull_request_id:
        stmt = stmt.where(ReviewRun.pull_request_id == pull_request_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.options(selectinload(ReviewRun.pull_request).selectinload(PullRequest.repository))
    rows = db.scalars(stmt.order_by(ReviewRun.created_at.desc()).limit(limit).offset(offset))
    return list(rows), total


def get_review_run_for_user(db: Session, user: User, run_id: uuid.UUID) -> ReviewRun | None:
    stmt = (
        _user_runs_query(user)
        .where(ReviewRun.id == run_id)
        .options(
            selectinload(ReviewRun.findings),
            selectinload(ReviewRun.agent_executions),
            selectinload(ReviewRun.test_suggestions),
        )
    )
    return db.scalar(stmt)


def get_finding_for_user(db: Session, user: User, finding_id: uuid.UUID) -> Finding | None:
    stmt = (
        select(Finding)
        .join(ReviewRun, Finding.review_run_id == ReviewRun.id)
        .join(PullRequest, ReviewRun.pull_request_id == PullRequest.id)
        .join(Repository, PullRequest.repository_id == Repository.id)
        .where(Finding.id == finding_id, Repository.owner_user_id == user.id)
    )
    return db.scalar(stmt)


def set_finding_status(db: Session, finding: Finding, status: FindingStatus) -> Finding:
    if finding.status == FindingStatus.published:
        raise ValueError("a published finding can't change status")
    finding.status = status
    db.flush()
    return finding


def mark_run(db: Session, run: ReviewRun, status: ReviewStatus, error: str | None = None) -> None:
    run.status = status
    now = datetime.now(UTC)
    if status == ReviewStatus.running and run.started_at is None:
        run.started_at = now
    if status in (ReviewStatus.completed, ReviewStatus.failed, ReviewStatus.cancelled):
        run.completed_at = now
    if error is not None:
        run.error = error[:2000]
    db.flush()


def severity_counts(findings: list[Finding]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.severity.value] = counts.get(f.severity.value, 0) + 1
    return counts
