"""Phase 7: guideline ingestion, retrieval with citations, and the MCP server."""

import asyncio
import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select

from app.core.config import Settings
from app.models import RagChunk, RagDocument, ReviewRun
from app.rag.embeddings import HashingEmbedder
from app.rag.ingest import KNOWLEDGE_DIR, chunk_sections, ingest_paths, parse_markdown
from app.rag.retriever import Retriever, build_queries
from app.services.review_runner import run_review
from tests.github_fakes import FakeGitHub
from tests.test_github_flow import SETTINGS, _install, _post, _pr_event, queued  # noqa: F401

E = HashingEmbedder()


# ---------------------------------------------------------------- unit
def test_hashing_embedder_is_deterministic_and_normalised():
    a, b = E.embed(["SQL injection in query", "SQL injection in query"], "query")
    assert a == b and len(a) == 768
    assert abs(sum(v * v for v in a) - 1) < 1e-9


def test_parse_markdown_front_matter_and_sections():
    doc = parse_markdown(
        "---\nsource: Team\ntitle: Rules\nagents: security, bug, nope\ncwe: cwe-89\n---\n"
        "intro\n## One\nfirst\n\n## Two\nsecond\n"
    )
    assert (doc.source, doc.title, doc.agents, doc.cwe) == ("Team", "Rules", ["security", "bug"],
                                                            ["CWE-89"])  # fmt: skip
    assert [h for h, _ in doc.sections] == ["Rules", "One", "Two"]


def test_long_sections_are_split_by_paragraph():
    body = "\n\n".join(["word " * 120] * 6)  # ~3,600 chars in one section
    chunks = chunk_sections(parse_markdown(f"## Big\n{body}"))
    assert len(chunks) >= 3 and all(len(t) <= 1600 for _, t in chunks)


def test_every_builtin_document_parses():
    files = sorted(KNOWLEDGE_DIR.glob("*.md"))
    assert len(files) >= 12
    for f in files:
        doc = parse_markdown(f.read_text(encoding="utf-8"))
        assert doc.sections and doc.url and doc.url.startswith("https://"), f.name


def test_queries_use_scanner_evidence():
    state = {
        "title": "Add search",
        "static": {"findings": [{"cwe": "CWE-89", "message": "SQL built with f-string"}],
                   "structures": [{"functions": [{"name": "search_users"}]}]},
    }  # fmt: skip
    queries, cwes = build_queries(state)
    assert cwes == {"CWE-89"}
    assert "SQL built" in queries["security"] and "SQL built" not in queries["quality"]
    assert "search_users" in queries["bug"]


# ---------------------------------------------------------------- database
@pytest.fixture
def knowledge(db):
    counts = ingest_paths(db, [KNOWLEDGE_DIR], E)
    db.flush()
    return counts


@pytest.mark.integration
def test_ingestion_is_idempotent(db, knowledge):
    assert knowledge["created"] >= 12
    chunks = db.scalar(select(func.count(RagChunk.id)))
    again = ingest_paths(db, [KNOWLEDGE_DIR], E)
    assert again == {"created": 0, "updated": 0, "unchanged": knowledge["created"]}
    assert db.scalar(select(func.count(RagChunk.id))) == chunks


@pytest.mark.integration
def test_changed_document_is_replaced(db, knowledge, tmp_path):
    f = tmp_path / "team.md"
    f.write_text("---\ntitle: Team rules\nsource: Acme\n---\n## Logging\nNever log tokens.\n")
    assert ingest_paths(db, [f], E)["created"] == 1
    f.write_text("---\ntitle: Team rules\nsource: Acme\n---\n## Logging\nNever log secrets.\n")
    assert ingest_paths(db, [f], E)["updated"] == 1
    docs = db.scalars(select(RagDocument).where(RagDocument.source == "Acme")).all()
    assert len(docs) == 1 and "secrets" in docs[0].chunks[0].content


@pytest.mark.integration
def test_retriever_returns_cwe_matched_guidance_per_agent(db, knowledge):
    retriever = Retriever(E, lambda: db, k=3)
    state = {
        "title": "user lookup",
        "static": {"findings": [{"cwe": "CWE-89", "message":
                                 "SQL query built with string formatting"}]},
    }  # fmt: skip
    found = retriever(state)
    assert found["security"][0].title.startswith("SQL Injection Prevention")
    assert "CWE-89" in found["security"][0].cwe and found["security"][0].url
    # agents only get documents tagged for them
    assert all("Injection" not in g.title for g in found["performance"])


@pytest.mark.integration
def test_review_findings_cite_retrieved_guidance(api, queued, db, knowledge):  # noqa: F811

    _install(api)
    run_id = _post(api, "pull_request", _pr_event(), "rag-1").json()["review_run_id"]
    status = run_review(
        run_id,
        session_factory=lambda: db,
        client_factory=FakeGitHub().client_factory(),
        settings=SETTINGS,
        checkpointer=InMemorySaver(),
        retriever=Retriever(E, lambda: db),
    )
    assert status == "completed"
    run = db.get(ReviewRun, uuid.UUID(run_id))
    sqli = next(f for f in run.findings if f.cwe_id == "CWE-89")
    assert any("SQL Injection" in r["title"] and r["url"] for r in sqli.references)


@pytest.mark.integration
def test_guidelines_api(api, auth_headers, knowledge):
    r = api.get("/api/v1/guidelines", headers=auth_headers)
    assert r.status_code == 200 and len(r.json()) >= 12
    params = {"q": "unsafe pickle.loads deserialisation", "agent": "security"}
    r = api.get("/api/v1/guidelines/search", params=params, headers=auth_headers)
    assert r.json()["embedder"] == "hashing-v1"
    assert r.json()["results"][0]["title"].startswith("Deserialization")
    assert api.get("/api/v1/guidelines").status_code == 401


@pytest.mark.integration
def test_mcp_server_tools_are_read_only_and_scoped(api, db, auth_headers, knowledge):
    from app.mcp_server import MCPConfigError, build_server

    with pytest.raises(MCPConfigError):
        build_server(lambda: db, Settings(mcp_user_email=None))
    server = build_server(lambda: db, Settings(mcp_user_email="alice@example.com"), E)

    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {"list_repositories", "list_reviews", "get_review",
                                       "search_guidelines"}  # fmt: skip
    assert all(t.annotations.readOnlyHint for t in tools)

    def call(name, **args):
        _, structured = asyncio.run(server.call_tool(name, args))
        return structured.get("result", structured)

    api.post("/api/v1/repositories", json={"full_name": "alice/app"}, headers=auth_headers)
    assert [r["full_name"] for r in call("list_repositories")] == ["alice/app"]
    hits = call("search_guidelines", query="subprocess shell=True command injection",
                agent="security")  # fmt: skip
    assert hits[0]["title"].startswith("OS Command Injection")
    assert call("get_review", review_id=str(uuid.uuid4())) == {"error": "review not found"}
    assert call("list_reviews") == []


@pytest.mark.integration
def test_cite_finds_document_by_exact_cwe(db, knowledge):
    refs = Retriever(E, lambda: db).cite({"CWE-918", "CWE-78", "CWE-99999"})
    assert refs["CWE-918"]["title"].startswith("Server Side Request Forgery")
    assert refs["CWE-78"]["url"].startswith("https://cheatsheetseries.owasp.org/")
    assert "CWE-99999" not in refs
