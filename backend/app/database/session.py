"""Database engine and session factory (SQLAlchemy 2, sync, psycopg 3 driver).

The API endpoints and the Celery worker are both synchronous, so one sync engine is enough.
FastAPI runs sync endpoints in a thread pool, so they don't block the event loop.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.sqlalchemy_database_url,
        echo=settings.db_echo,
        pool_pre_ping=True,  # drop dead connections after a DB restart
        pool_size=5,
        max_overflow=10,
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()
