import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbDep, SettingsDep, not_found
from app.core.ratelimit import limit_by_user
from app.integrations.github import GitHubError
from app.schemas import (
    AuditLogOut,
    FindingOut,
    FindingStatusUpdate,
    Page,
    ReviewRunDetail,
    ReviewRunOut,
)
from app.services import audit
from app.services import reviews as review_service
from app.services.publish import PublishError, publish_review

router = APIRouter(tags=["reviews"])


@router.get("/reviews", response_model=Page[ReviewRunOut])
def list_reviews(
    db: DbDep,
    user: CurrentUser,
    pull_request_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    items, total = review_service.list_review_runs(db, user, pull_request_id, limit, offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/reviews/{run_id}", response_model=ReviewRunDetail)
def get_review(run_id: uuid.UUID, db: DbDep, user: CurrentUser):
    run = review_service.get_review_run_for_user(db, user, run_id)
    if run is None:
        raise not_found("Review")
    return run


@router.patch("/findings/{finding_id}", response_model=FindingOut)
def update_finding(finding_id: uuid.UUID, body: FindingStatusUpdate, db: DbDep, user: CurrentUser):
    finding = review_service.get_finding_for_user(db, user, finding_id)
    if finding is None:
        raise not_found("Finding")
    old = finding.status
    try:
        review_service.set_finding_status(db, finding, body.status)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    audit.record(
        db,
        "finding.status",
        actor_user_id=user.id,
        actor_label="user",
        target_type="finding",
        target_id=finding.id,
        details={"from": old.value, "to": body.status.value},
    )
    db.commit()
    return finding


@router.get("/audit-logs", response_model=list[AuditLogOut])
def my_audit_logs(
    db: DbDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return audit.list_for_user(db, user.id, limit, offset)


class PublishRequest(BaseModel):
    finding_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


def get_publish_client_factory():
    from app.services.github_access import client_for_repository

    return client_for_repository


@router.post("/reviews/{run_id}/publish", dependencies=[limit_by_user("publish", 10, 60)])
def publish(
    run_id: uuid.UUID,
    body: PublishRequest,
    db: DbDep,
    settings: SettingsDep,
    user: CurrentUser,
    client_factory: Annotated[object, Depends(get_publish_client_factory)],
):
    """Post approved findings to the PR as one GitHub review. Human-triggered only."""
    run = review_service.get_review_run_for_user(db, user, run_id)
    if run is None:
        raise not_found("Review")
    repo = run.pull_request.repository
    if repo.installation is None or not settings.github_app_configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Install the DevGuard GitHub App on this repository to publish comments",
        )
    try:
        with client_factory(settings, repo) as client:
            result = publish_review(db, settings, user, run, body.finding_ids, client)
    except PublishError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except GitHubError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"GitHub error {exc.status}") from None
    db.commit()
    return result
