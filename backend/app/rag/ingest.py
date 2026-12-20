"""Load guideline documents into pgvector.

    python -m app.rag.ingest                 # built-in OWASP/CWE summaries (app/rag/knowledge)
    python -m app.rag.ingest path/to/docs    # plus your team's own Markdown guidelines

Each Markdown file has a small front-matter block:

    ---
    source: OWASP Cheat Sheet Series
    title: SQL Injection Prevention
    url: https://...
    agents: security            # which agents may receive it (comma-separated)
    cwe: CWE-89                 # optional, used to cite guidance on matching findings
    ---
    ## Section heading
    text...

Every "## " section becomes one chunk (long sections are split by paragraph). Ingestion is
idempotent: a document is re-embedded only when its text or the embedder changes.
"""

import hashlib
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import RagChunk, RagDocument
from app.rag.embeddings import Embedder

logger = logging.getLogger(__name__)

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
MAX_CHUNK_CHARS = 1500
AGENTS = {"bug", "security", "quality", "performance", "tests"}


@dataclass
class GuideDoc:
    source: str
    title: str
    url: str | None
    agents: list[str]
    cwe: list[str]
    sections: list[tuple[str, str]] = field(default_factory=list)  # (heading, text)

    @property
    def text(self) -> str:
        return "\n".join(f"{h}\n{t}" for h, t in self.sections)


def parse_markdown(text: str, default_title: str = "Guideline") -> GuideDoc:
    meta: dict[str, str] = {}
    body = text.replace("\r\n", "\n")
    m = re.match(r"^---\n(.*?)\n---\n", body, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                meta[key.strip().lower()] = value.strip()
        body = body[m.end() :]

    def as_list(value: str | None) -> list[str]:
        return [v.strip() for v in (value or "").split(",") if v.strip()]

    agents = [a for a in as_list(meta.get("agents")) if a in AGENTS] or ["security"]
    doc = GuideDoc(
        source=meta.get("source", "Team guidelines")[:100],
        title=meta.get("title", default_title)[:300],
        url=meta.get("url") or None,
        agents=agents,
        cwe=[c.upper() for c in as_list(meta.get("cwe"))],
    )
    heading, buf = doc.title, []
    for line in body.splitlines():
        if line.startswith("## "):
            if "".join(buf).strip():
                doc.sections.append((heading, "\n".join(buf).strip()))
            heading, buf = line[3:].strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        doc.sections.append((heading, "\n".join(buf).strip()))
    return doc


def chunk_sections(doc: GuideDoc) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    for heading, text in doc.sections:
        part = ""
        for para in re.split(r"\n\s*\n", text):
            if part and len(part) + len(para) > MAX_CHUNK_CHARS:
                chunks.append((heading, part.strip()))
                part = ""
            part += para + "\n\n"
        if part.strip():
            chunks.append((heading, part.strip()))
    return chunks


def ingest_document(db: Session, doc: GuideDoc, embedder: Embedder) -> str:
    """Returns "unchanged", "updated" or "created"."""
    digest = hashlib.sha256(f"{embedder.name}\n{doc.source}\n{doc.text}".encode()).hexdigest()
    if db.scalar(select(RagDocument).where(RagDocument.content_hash == digest)):
        return "unchanged"
    existing = db.scalar(
        select(RagDocument).where(RagDocument.source == doc.source, RagDocument.title == doc.title)
    )
    outcome = "created"
    if existing:
        db.execute(delete(RagDocument).where(RagDocument.id == existing.id))
        db.flush()
        outcome = "updated"

    chunks = chunk_sections(doc)
    # The title and heading are embedded with the text so short sections still match.
    vectors = embedder.embed([f"{doc.title}. {h}\n{t}" for h, t in chunks], "document")
    row = RagDocument(source=doc.source, title=doc.title, url=doc.url, content_hash=digest)
    db.add(row)
    for i, ((heading, text), vec) in enumerate(zip(chunks, vectors, strict=True)):
        row.chunks.append(
            RagChunk(
                chunk_index=i,
                heading=heading[:300],
                content=text,
                embedding=vec,
                details={"embedder": embedder.name, "agents": doc.agents, "cwe": doc.cwe},
            )
        )
    db.flush()
    return outcome


def ingest_paths(db: Session, paths: list[Path], embedder: Embedder) -> dict[str, int]:
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    files: list[Path] = []
    for p in paths:
        files += sorted(p.glob("**/*.md")) if p.is_dir() else [p]
    for f in files:
        doc = parse_markdown(f.read_text(encoding="utf-8"), default_title=f.stem)
        if not doc.sections:
            continue
        counts[ingest_document(db, doc, embedder)] += 1
    return counts


def main(argv: list[str]) -> None:
    from app.core.config import get_settings
    from app.database.session import get_sessionmaker
    from app.rag.embeddings import build_embedder

    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    embedder = build_embedder(settings)
    paths = [KNOWLEDGE_DIR, *(Path(a) for a in argv)]
    with get_sessionmaker()() as db:
        counts = ingest_paths(db, paths, embedder)
        db.commit()
    print(f"Embedder {embedder.name}: {counts}")


if __name__ == "__main__":
    main(sys.argv[1:])
