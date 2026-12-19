import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import User


class EmailAlreadyRegistered(Exception):
    pass


def get_user(db: Session, user_id: uuid.UUID) -> User | None:
    return db.get(User, user_id)


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.email) == email.lower()))


def create_user(db: Session, email: str, password: str, name: str | None = None) -> User:
    if get_user_by_email(db, email):
        raise EmailAlreadyRegistered(email)
    user = User(email=email.lower(), hashed_password=hash_password(password), name=name)
    db.add(user)
    db.flush()
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = get_user_by_email(db, email)
    if not verify_password(password, user.hashed_password if user else None):
        return None
    if user is None or not user.is_active:
        return None
    return user


def upsert_github_user(
    db: Session,
    github_id: int,
    login: str,
    name: str | None,
    avatar_url: str | None,
    email: str | None,
) -> User:
    """Create or update the user who signed in with GitHub OAuth (Phase 3)."""
    user = db.scalar(select(User).where(User.github_id == github_id))
    if user is None and email:
        user = get_user_by_email(db, email)  # link an existing local account by email
    if user is None:
        user = User(github_id=github_id, email=email.lower() if email else None)
        db.add(user)
    user.github_id = github_id
    user.github_login = login
    user.name = name or user.name
    user.avatar_url = avatar_url
    db.flush()
    return user
