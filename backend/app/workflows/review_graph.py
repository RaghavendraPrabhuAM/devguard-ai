"""The LangGraph review workflow.

receive_pr → fetch_context → parse_code → run_scanners ─┬─(no reviewable files)──────────┐
                                                        └→ retrieve_guidance               │
              ┌──────────┬───────────┬──────────┬───────────┐                            │
            bug_agent security_agent quality_agent performance_agent test_agent (parallel) │
              └──────────┴───────────┴──────────┴───────────┘                            │
                                   → aggregate → verify → generate_report ←──────────────┘
                                                          → store_results → END

Publishing to GitHub is NOT a node: it only happens after a human approves findings in the
dashboard (services/publish.py).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy
from sqlalchemy.orm import Session

from app.agents import AgentSet, CandidateFinding, Guidance, ReviewInput
from app.core.config import Settings
from app.integrations.github import GitHubClient, GitHubError
from app.models import Repository, ReviewRun
from app.scanners import parse_structures, run_external_scanners
from app.scanners.models import StaticAnalysis
from app.services.pr_context import ChangedFile, fetch_pr_context
from app.workflows.report import build_report
from app.workflows.state import ReviewState
from app.workflows.store import store_results

logger = logging.getLogger(__name__)

AGENT_NODES = {
    "bug_agent": "bug",
    "security_agent": "security",
    "quality_agent": "quality",
    "performance_agent": "performance",
}


Retriever = Callable[[ReviewState], dict[str, list[Guidance]]]


@dataclass
class WorkflowDeps:
    settings: Settings
    session_factory: Callable[[], Session]
    client_factory: Callable[[Settings, Repository], GitHubClient]
    agents: AgentSet
    retriever: Retriever | None = None  # RAG, Phase 7
    on_node: Callable[[str], None] = field(default=lambda name: None)  # test hook


def _github_retryable(exc: Exception) -> bool:
    return isinstance(exc, GitHubError) and exc.status in (0, 502, 503, 504)


def _review_input(state: ReviewState) -> ReviewInput:
    guidance = {
        agent: [Guidance(**g) for g in items] for agent, items in state.get("guidance", {}).items()
    }
    return ReviewInput(
        repo=state["repo"],
        pr_number=state["pr_number"],
        title=state.get("title", ""),
        files=[ChangedFile.from_dict(f) for f in state.get("files", [])],
        static=StaticAnalysis.model_validate(state.get("static") or {}),
        guidance=guidance,
    )


def build_review_graph(deps: WorkflowDeps, checkpointer=None):
    def progress(state: ReviewState, step: str) -> None:
        deps.on_node(step)
        with deps.session_factory() as db:
            run = db.get(ReviewRun, _uuid(state["run_id"]))
            run.current_step = step
            db.commit()

    # ------------------------------------------------------------------ nodes
    def receive_pr(state: ReviewState) -> dict[str, Any]:
        progress(state, "receive_pr")
        with deps.session_factory() as db:
            run = db.get(ReviewRun, _uuid(state["run_id"]))
            pr = run.pull_request
            return {
                "repo": pr.repository.full_name,
                "pr_number": pr.number,
                "title": pr.title or "",
                "simulated": deps.agents.simulated,
                "agent_results": [],
            }

    def fetch_context(state: ReviewState) -> dict[str, Any]:
        progress(state, "fetch_context")
        with deps.session_factory() as db:
            run = db.get(ReviewRun, _uuid(state["run_id"]))
            pr = run.pull_request
            with deps.client_factory(deps.settings, pr.repository) as client:
                ctx = fetch_pr_context(client, deps.settings, state["repo"], state["pr_number"])
            pr.title, pr.author_login, pr.html_url = ctx.title[:500], ctx.author, ctx.html_url
            pr.head_sha, pr.base_sha = ctx.head_sha, ctx.base_sha
            pr.head_ref, pr.base_ref = ctx.head_ref, ctx.base_ref
            run.head_sha = ctx.head_sha
            db.commit()
        return {
            "files": [f.to_dict() for f in ctx.reviewable_files],
            "skipped": ctx.skipped,
            "head_sha": ctx.head_sha,
            "title": ctx.title,
        }

    def parse_code(state: ReviewState) -> dict[str, Any]:
        progress(state, "parse_code")
        files = [ChangedFile.from_dict(f) for f in state.get("files", [])]
        return {"static": parse_structures(files).model_dump(mode="json")}

    def run_scanners(state: ReviewState) -> dict[str, Any]:
        progress(state, "run_scanners")
        files = [ChangedFile.from_dict(f) for f in state.get("files", [])]
        static = StaticAnalysis.model_validate(state["static"])
        findings, runs = run_external_scanners(files, deps.settings)
        static.findings, static.runs = findings, static.runs + runs
        return {"static": static.model_dump(mode="json")}

    def route_after_scan(state: ReviewState) -> str:
        return "retrieve_guidance" if state.get("files") else "generate_report"

    def retrieve_guidance(state: ReviewState) -> dict[str, Any]:
        progress(state, "retrieve_guidance")
        if deps.retriever is None:
            return {"guidance": {}}
        try:
            found = deps.retriever(state)
        except Exception as exc:  # RAG is helpful, never essential
            logger.warning("Guidance retrieval failed: %s", exc)
            return {"guidance": {}}
        return {"guidance": {k: [g.__dict__ for g in v] for k, v in found.items()}}

    def make_agent_node(node_name: str, agent_name: str):
        agent = next(a for a in deps.agents.finders if a.name == agent_name)

        def node(state: ReviewState) -> dict[str, Any]:
            deps.on_node(node_name)
            return {"agent_results": [agent.run(_review_input(state)).model_dump(mode="json")]}

        return node

    def test_agent(state: ReviewState) -> dict[str, Any]:
        deps.on_node("test_agent")
        return {
            "agent_results": [deps.agents.tests.run(_review_input(state)).model_dump(mode="json")]
        }

    def aggregate(state: ReviewState) -> dict[str, Any]:
        progress(state, "aggregate")
        candidates = [f for r in state.get("agent_results", []) for f in r.get("findings", [])]
        return {"candidates": candidates}

    def verify(state: ReviewState) -> dict[str, Any]:
        progress(state, "verify")
        verifier = deps.agents.verifier
        candidates = [CandidateFinding.model_validate(c) for c in state.get("candidates", [])]
        result = verifier.run(_review_input(state), candidates)
        _cite_by_cwe(deps, result.findings)
        return {
            "verification": result.model_dump(mode="json"),
            "dropped": getattr(verifier, "dropped_reasons", []),
        }

    def generate_report(state: ReviewState) -> dict[str, Any]:
        progress(state, "generate_report")
        return {"report_markdown": build_report(state)}

    def store(state: ReviewState) -> dict[str, Any]:
        progress(state, "store_results")
        with deps.session_factory() as db:
            store_results(db, state)
            db.commit()
        return {}

    # ------------------------------------------------------------------ graph
    g = StateGraph(ReviewState)
    g.add_node("receive_pr", receive_pr)
    g.add_node(
        "fetch_context",
        fetch_context,
        retry_policy=RetryPolicy(max_attempts=3, initial_interval=2.0, retry_on=_github_retryable),
    )
    g.add_node("parse_code", parse_code)
    g.add_node("run_scanners", run_scanners)
    g.add_node("retrieve_guidance", retrieve_guidance)
    for node_name, agent_name in AGENT_NODES.items():
        g.add_node(node_name, make_agent_node(node_name, agent_name))
    g.add_node("test_agent", test_agent)
    g.add_node("aggregate", aggregate)
    g.add_node("verify", verify)
    g.add_node("generate_report", generate_report)
    g.add_node("store_results", store, retry_policy=RetryPolicy(max_attempts=3))

    g.add_edge(START, "receive_pr")
    g.add_edge("receive_pr", "fetch_context")
    g.add_edge("fetch_context", "parse_code")
    g.add_edge("parse_code", "run_scanners")
    g.add_conditional_edges("run_scanners", route_after_scan,
                            ["retrieve_guidance", "generate_report"])  # fmt: skip
    parallel = [*AGENT_NODES, "test_agent"]
    for node_name in parallel:
        g.add_edge("retrieve_guidance", node_name)  # fan-out: all run in the same step
    g.add_edge(parallel, "aggregate")  # fan-in: waits for ALL parallel agents
    g.add_edge("aggregate", "verify")
    g.add_edge("verify", "generate_report")
    g.add_edge("generate_report", "store_results")
    g.add_edge("store_results", END)
    return g.compile(checkpointer=checkpointer)


def _cite_by_cwe(deps: WorkflowDeps, findings: list) -> None:
    """Give findings with a CWE but no reference the knowledge-base document for that CWE."""
    cite = getattr(deps.retriever, "cite", None)
    missing = {f.cwe_id.upper() for f in findings if f.cwe_id and not f.references}
    if cite is None or not missing:
        return
    try:
        refs = cite(missing)
    except Exception as exc:  # citations are a bonus, never a failure
        logger.warning("CWE citation lookup failed: %s", exc)
        return
    for f in findings:
        if f.cwe_id and not f.references and f.cwe_id.upper() in refs:
            f.references = [refs[f.cwe_id.upper()]]


def _uuid(value: str):
    import uuid

    return uuid.UUID(value)
