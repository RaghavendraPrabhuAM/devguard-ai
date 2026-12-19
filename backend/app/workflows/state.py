"""The typed state that flows through every node of the review graph.

Everything is plain JSON-able data (dicts/lists/str), so the Postgres checkpointer can save it
after each node and a crashed worker can resume exactly where it stopped.
Fields written by parallel nodes use a reducer (operator.add) so their outputs are merged
instead of overwriting each other.
"""

import operator
from typing import Annotated, Any, TypedDict


class ReviewState(TypedDict, total=False):
    run_id: str
    repo: str
    pr_number: int
    title: str
    head_sha: str
    files: list[dict[str, Any]]  # ChangedFile.to_dict()
    skipped: list[dict[str, str]]
    static: dict[str, Any]  # StaticAnalysis.model_dump()
    guidance: dict[str, list[dict[str, Any]]]  # agent name -> Guidance dicts (Phase 7)
    agent_results: Annotated[list[dict[str, Any]], operator.add]  # fan-in from parallel agents
    candidates: list[dict[str, Any]]
    verification: dict[str, Any]
    dropped: list[dict[str, Any]]
    report_markdown: str
    simulated: bool
