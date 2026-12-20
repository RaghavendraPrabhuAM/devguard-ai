"""Retrieve guidance for each agent from pgvector.

For every agent we build a query from what this PR actually contains (scanner rule messages
and CWE ids, changed function names, the PR title), embed all queries in one call, and take
the closest chunks that (a) were made by the same embedder, (b) are tagged for that agent and
(c) clear the embedder's similarity threshold. Chunks whose CWE matches a scanner hit get a
small boost, so concrete evidence wins over vague similarity.
"""

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.context import Guidance
from app.core.config import Settings
from app.models import RagChunk, RagDocument
from app.rag.embeddings import Embedder, build_embedder

logger = logging.getLogger(__name__)

AGENT_FOCUS = {
    "security": "security vulnerability injection secrets authentication",
    "bug": "error handling exceptions None resources logic bug",
    "quality": "maintainable code complexity duplication naming",
    "performance": "performance N+1 queries loops I/O",
    "tests": "unit tests edge cases pytest",
}


def search(
    db: Session,
    embedder: Embedder,
    query_vec: list[float],
    agent: str | None = None,
    k: int = 3,
    boost_cwe: set[str] | None = None,
) -> list[Guidance]:
    distance = RagChunk.embedding.cosine_distance(query_vec).label("distance")
    stmt = (
        select(RagChunk, RagDocument, distance)
        .join(RagDocument)
        .where(RagChunk.details["embedder"].astext == embedder.name)
        .order_by(distance)
        .limit(k * 4)
    )
    if agent:
        stmt = stmt.where(RagChunk.details["agents"].contains([agent]))
    scored: list[Guidance] = []
    for chunk, doc, dist in db.execute(stmt):
        score = 1 - float(dist)
        cwe = list(chunk.details.get("cwe", []))
        if boost_cwe and boost_cwe & set(cwe):
            score += 0.15
        if score < embedder.min_score:
            continue
        scored.append(
            Guidance(
                source=doc.source,
                title=f"{doc.title}: {chunk.heading}" if chunk.heading else doc.title,
                content=chunk.content,
                url=doc.url,
                score=round(score, 3),
                cwe=cwe,
            )
        )
    scored.sort(key=lambda g: g.score, reverse=True)
    seen, out = set(), []
    for g in scored:  # at most one chunk per document per agent keeps the prompt varied
        if g.title.split(":")[0] not in seen:
            seen.add(g.title.split(":")[0])
            out.append(g)
    return out[:k]


def build_queries(state: dict[str, Any]) -> tuple[dict[str, str], set[str]]:
    static = state.get("static") or {}
    hits = static.get("findings", [])
    cwes = {h["cwe"].upper() for h in hits if h.get("cwe")}
    messages = " ".join(f"{h.get('cwe') or ''} {h.get('message', '')}" for h in hits[:15])
    functions = " ".join(
        fn["name"] for s in static.get("structures", []) for fn in s.get("functions", [])[:20]
    )
    title = state.get("title", "")
    queries = {
        agent: f"{focus}. {title}. {messages if agent == 'security' else ''} {functions}"[:2000]
        for agent, focus in AGENT_FOCUS.items()
    }
    return queries, cwes


class Retriever:
    def __init__(self, embedder: Embedder, session_factory: Callable[[], Session], k: int = 3):
        self.embedder, self.session_factory, self.k = embedder, session_factory, k

    def __call__(self, state: dict[str, Any]) -> dict[str, list[Guidance]]:
        queries, cwes = build_queries(state)
        agents = list(queries)
        vectors = self.embedder.embed([queries[a] for a in agents], "query")
        with self.session_factory() as db:
            return {
                agent: search(db, self.embedder, vec, agent, self.k, cwes)
                for agent, vec in zip(agents, vectors, strict=True)
            }

    def cite(self, cwes: set[str]) -> dict[str, dict[str, str | None]]:
        """A reference for each CWE id, by exact CWE tag (no similarity guessing). Used after
        verification for findings whose CWE was not covered by the retrieved guidance."""
        out: dict[str, dict[str, str | None]] = {}
        if not cwes:
            return out
        with self.session_factory() as db:
            for cwe in sorted(cwes):
                row = db.execute(
                    select(RagChunk, RagDocument)
                    .join(RagDocument)
                    .where(RagChunk.details["embedder"].astext == self.embedder.name)
                    .where(RagChunk.details["cwe"].contains([cwe]))
                    .order_by(RagChunk.chunk_index)
                    .limit(1)
                ).first()
                if row:
                    chunk, doc = row
                    title = f"{doc.title}: {chunk.heading}" if chunk.heading else doc.title
                    out[cwe] = {"source": doc.source, "title": title, "url": doc.url}
        return out


def default_retriever(settings: Settings, session_factory: Callable[[], Session]):
    if not settings.rag_enabled:
        return None
    return Retriever(build_embedder(settings), session_factory, settings.rag_top_k)
