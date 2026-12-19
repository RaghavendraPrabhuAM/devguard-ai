"""Repository and pull request data access, always scoped to the requesting user."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PullRequest, Repository, User


class RepositoryAlreadyExists(Exception):
    pass


def list_repositories(db: Session, user: User) -> list[Repository]:
    stmt = (
        select(Repository).where(Repository.owner_user_id == user.id).order_by(Repository.full_name)
    )
    return list(db.scalars(stmt))


def get_repository_for_user(db: Session, user: User, repo_id: uuid.UUID) -> Repository | None:
    repo = db.get(Repository, repo_id)
    # Same "not found" whether it doesn't exist or belongs to someone else: no id probing.
    if repo is None or repo.owner_user_id != user.id:
        return None
    return repo


def get_repository_by_full_name(db: Session, full_name: str) -> Repository | None:
    return db.scalar(
        select(Repository).where(func.lower(Repository.full_name) == full_name.lower())
    )


def create_repository(
    db: Session,
    user: User,
    full_name: str,
    default_branch: str = "main",
    private: bool = False,
    github_repo_id: int | None = None,
    installation_id: uuid.UUID | None = None,
) -> Repository:
    if get_repository_by_full_name(db, full_name):
        raise RepositoryAlreadyExists(full_name)
    repo = Repository(
        owner_user_id=user.id,
        full_name=full_name,
        default_branch=default_branch,
        private=private,
        github_repo_id=github_repo_id,
        installation_id=installation_id,
    )
    db.add(repo)
    db.flush()
    return repo


def list_pull_requests(db: Session, repo: Repository, limit: int = 50) -> list[PullRequest]:
    stmt = (
        select(PullRequest)
        .where(PullRequest.repository_id == repo.id)
        .order_by(PullRequest.updated_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt))


def upsert_pull_request(db: Session, repo: Repository, number: int, **fields) -> PullRequest:
    pr = db.scalar(
        select(PullRequest).where(
            PullRequest.repository_id == repo.id, PullRequest.number == number
        )
    )
    if pr is None:
        pr = PullRequest(repository_id=repo.id, number=number)
        db.add(pr)
    for key, value in fields.items():
        setattr(pr, key, value)
    db.flush()
    return pr


def get_pull_request_for_user(db: Session, user: User, pr_id: uuid.UUID) -> PullRequest | None:
    pr = db.get(PullRequest, pr_id)
    if pr is None or pr.repository.owner_user_id != user.id:
        return None
    return pr
