"""Runs one review through the LangGraph workflow. Called by the Celery task (or tests).

Checkpointing: the graph's thread_id is the review run id. After every node, LangGraph saves
the state in PostgreSQL. If the worker dies mid-review, Celery redelivers the task
(acks_late), we see the run is still "running" with a saved checkpoint, and we RESUME from the
last completed node instead of starting again (no repeated LLM spend).
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.agents import AgentSet, build_agents
from app.core.config import Settings, get_settings
from app.database.session import get_sessionmaker
from app.integrations.github import GitHubError
from app.models import ReviewRun, ReviewStatus
from app.services import audit
from app.services import reviews as review_service
from app.services.github_access import client_for_repository
from app.workflows.review_graph import WorkflowDeps, build_review_graph

logger = logging.getLogger(__name__)

FINAL = (ReviewStatus.completed, ReviewStatus.failed, ReviewStatus.cancelled)


@contextmanager
def postgres_checkpointer(settings: Settings) -> Iterator[object]:
    from langgraph.checkpoint.postgres import PostgresSaver

    # psycopg wants a plain libpq URL, not SQLAlchemy's "postgresql+psycopg://" form.
    url = settings.sqlalchemy_database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()  # creates/migrates LangGraph's own checkpoint tables; idempotent
        yield saver


def run_review(
    review_run_id: str | uuid.UUID,
    session_factory: Callable[[], Session] | None = None,
    client_factory=None,
    settings: Settings | None = None,
    agents: AgentSet | None = None,
    checkpointer=None,
    retriever=None,
    on_node: Callable[[str], None] | None = None,
) -> str:
    settings = settings or get_settings()
    session_factory = session_factory or get_sessionmaker()
    run_id = str(review_run_id)

    with session_factory() as db:
        run = db.get(ReviewRun, uuid.UUID(run_id))
        if run is None:
            logger.warning("Review run %s not found", run_id)
            return "missing"
        if run.status in FINAL:
            return run.status.value  # duplicate delivery of a finished run
        resuming = run.status == ReviewStatus.running
        review_service.mark_run(db, run, ReviewStatus.running)
        db.commit()

    if retriever is None:
        from app.rag.retriever import default_retriever

        retriever = default_retriever(settings, session_factory)
    deps = WorkflowDeps(
        settings=settings,
        session_factory=session_factory,
        client_factory=client_factory or client_for_repository,
        agents=agents or build_agents(settings),
        retriever=retriever,
        on_node=on_node or (lambda name: None),
    )
    config = {"configurable": {"thread_id": run_id}}

    try:
        if checkpointer is not None:
            _invoke(deps, checkpointer, config, run_id, resuming)
        else:
            with postgres_checkpointer(settings) as saver:
                _invoke(deps, saver, config, run_id, resuming)
        status, error = ReviewStatus.completed, None
    except GitHubError as exc:
        status, error = ReviewStatus.failed, str(exc)
    except Exception as exc:  # never leave a run stuck in "running"
        logger.exception("Review %s crashed", run_id)
        status, error = ReviewStatus.failed, f"{type(exc).__name__}: {str(exc)[:300]}"

    with session_factory() as db:
        run = db.get(ReviewRun, uuid.UUID(run_id))
        review_service.mark_run(db, run, status, error=error)
        run.current_step = "done" if status == ReviewStatus.completed else run.current_step
        audit.record(
            db,
            f"review.{status.value}",
            actor_label="worker",
            target_type="review_run",
            target_id=run.id,
            details={"pr": run.pull_request.number, "findings": len(run.findings)},
        )
        db.commit()
    return status.value


def _invoke(deps: WorkflowDeps, saver, config: dict, run_id: str, resuming: bool) -> None:
    graph = build_review_graph(deps, checkpointer=saver)
    snapshot = graph.get_state(config)
    if resuming and snapshot.next:
        logger.info("Resuming review %s at %s", run_id, list(snapshot.next))
        graph.invoke(None, config)
    else:
        graph.invoke({"run_id": run_id}, config)
