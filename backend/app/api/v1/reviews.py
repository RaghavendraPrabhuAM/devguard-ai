import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbDep, not_found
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
