from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.core.ratelimit import limit_by_user
from app.models import RagChunk, RagDocument
from app.rag.embeddings import Embedder, build_embedder
from app.rag.retriever import search

router = APIRouter(prefix="/guidelines", tags=["guidelines"])


def get_embedder(settings: SettingsDep) -> Embedder:
    return build_embedder(settings)


@router.get("")
def list_guidelines(db: DbDep, user: CurrentUser):
    """Ingested guideline documents (the RAG knowledge base)."""
    rows = db.execute(
        select(RagDocument, func.count(RagChunk.id))
        .join(RagChunk, isouter=True)
        .group_by(RagDocument.id)
        .order_by(RagDocument.source, RagDocument.title)
    )
    return [
        {"id": str(d.id), "source": d.source, "title": d.title, "url": d.url, "chunks": n}
        for d, n in rows
    ]


@router.get("/search", dependencies=[limit_by_user("guideline_search", 30, 60)])
def search_guidelines(
    db: DbDep,
    user: CurrentUser,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    q: Annotated[str, Query(min_length=2, max_length=500)],
    agent: str | None = None,
    k: Annotated[int, Query(ge=1, le=10)] = 5,
):
    vec = embedder.embed([q], "query")[0]
    return {
        "embedder": embedder.name,
        "results": [g.__dict__ for g in search(db, embedder, vec, agent, k)],
    }
