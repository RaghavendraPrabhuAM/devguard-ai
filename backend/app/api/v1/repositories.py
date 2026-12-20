import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbDep, not_found
from app.core.ratelimit import limit_by_user
from app.schemas import PullRequestOut, RepositoryCreate, RepositoryOut, RepositoryUpdate
from app.services import audit
from app.services import repositories as repo_service

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.get("", response_model=list[RepositoryOut])
def list_repositories(db: DbDep, user: CurrentUser):
    return repo_service.list_repositories(db, user)


@router.post(
    "",
    response_model=RepositoryOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[limit_by_user("add_repository", 30, 3600)],
)
def add_repository(body: RepositoryCreate, db: DbDep, user: CurrentUser):
    """Add a repository by name. Normally repositories arrive automatically when the GitHub App
    is installed (Phase 3); this endpoint is for local testing and manual reviews."""
    try:
        repo = repo_service.create_repository(
            db, user, body.full_name, body.default_branch, body.private
        )
    except repo_service.RepositoryAlreadyExists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Repository already connected") from None
    audit.record(
        db,
        "repository.add",
        actor_user_id=user.id,
        actor_label="user",
        target_type="repository",
        target_id=repo.id,
        details={"full_name": repo.full_name},
    )
    db.commit()
    return repo


@router.get("/{repo_id}", response_model=RepositoryOut)
def get_repository(repo_id: uuid.UUID, db: DbDep, user: CurrentUser):
    repo = repo_service.get_repository_for_user(db, user, repo_id)
    if repo is None:
        raise not_found("Repository")
    return repo


@router.patch("/{repo_id}", response_model=RepositoryOut)
def update_repository(repo_id: uuid.UUID, body: RepositoryUpdate, db: DbDep, user: CurrentUser):
    repo = repo_service.get_repository_for_user(db, user, repo_id)
    if repo is None:
        raise not_found("Repository")
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(repo, key, value)
    audit.record(
        db,
        "repository.update",
        actor_user_id=user.id,
        actor_label="user",
        target_type="repository",
        target_id=repo.id,
        details=changes,
    )
    db.commit()
    return repo


@router.get("/{repo_id}/pulls", response_model=list[PullRequestOut])
def list_pull_requests(repo_id: uuid.UUID, db: DbDep, user: CurrentUser):
    repo = repo_service.get_repository_for_user(db, user, repo_id)
    if repo is None:
        raise not_found("Repository")
    return repo_service.list_pull_requests(db, repo)
