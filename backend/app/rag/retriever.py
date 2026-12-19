"""Guidance retrieval hook. Phase 6 ships a no-op; Phase 7 replaces it with pgvector search."""

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.config import Settings


def default_retriever(settings: Settings, session_factory: Callable[[], Session]):
    return None
