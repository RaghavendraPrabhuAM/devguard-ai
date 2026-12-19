"""Persist a finished workflow state: findings, test suggestions, agent executions, summary.
Idempotent: re-running for the same review replaces its previous results."""

import uuid
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import (
    AgentExecution,
    AgentStatus,
    Finding,
    FindingCategory,
    ReviewRun,
    Severity,
    TestSuggestion,
)
from app.workflows.report import severity_counts


def store_results(db: Session, state: dict[str, Any]) -> ReviewRun:
    run = db.get(ReviewRun, uuid.UUID(state["run_id"]))
    for model in (Finding, TestSuggestion, AgentExecution):
        db.execute(delete(model).where(model.review_run_id == run.id))

    verification = state.get("verification") or {}
    findings = verification.get("findings", [])
    for f in findings:
        db.add(
            Finding(
                review_run_id=run.id,
                agent=f["agent"],
                category=FindingCategory(f["category"]),
                severity=Severity(f["severity"]),
                title=f["title"][:300],
                description=f["description"],
                file_path=f["file_path"],
                start_line=f["start_line"],
                end_line=f["end_line"],
                code_snippet=f.get("code_snippet") or None,
                suggested_fix=f.get("suggested_fix") or None,
                cwe_id=f.get("cwe_id"),
                scanner_rule_id=f.get("scanner_rule_id"),
                evidence=f.get("evidence", {}),
                references=f.get("references", []),
                confidence=f.get("confidence", 0.5),
                fingerprint=f.get("evidence", {}).get("fingerprint"),
            )
        )

    results = state.get("agent_results", [])
    for r in [*results, verification] if verification else results:
        db.add(
            AgentExecution(
                review_run_id=run.id,
                agent_name=r["agent"],
                status=AgentStatus(r["status"]),
                model=r.get("model"),
                input_tokens=r.get("input_tokens", 0),
                output_tokens=r.get("output_tokens", 0),
                latency_ms=r.get("latency_ms", 0),
                attempts=r.get("attempts", 0),
                error=r.get("error"),
            )
        )
        for t in r.get("tests", []):
            db.add(
                TestSuggestion(
                    review_run_id=run.id,
                    file_path=t["file_path"],
                    target_function=t.get("target_function"),
                    description=t.get("description", ""),
                    test_code=t["test_code"],
                    framework=t.get("framework", "pytest"),
                )
            )

    static = state.get("static") or {}
    files = state.get("files", [])
    run.report_markdown = state.get("report_markdown")
    run.summary = {
        "severity_counts": severity_counts(findings),
        "findings_total": len(findings),
        "candidates_total": len(state.get("candidates", [])),
        "dropped_by_verification": state.get("dropped", [])[:100],
        "tests_suggested": sum(len(r.get("tests", [])) for r in results),
        "simulated": bool(state.get("simulated")),
        "agents": {r["agent"]: r["status"] for r in results},
        "tokens": {
            "input": sum(r.get("input_tokens", 0) for r in [*results, verification] if r),
            "output": sum(r.get("output_tokens", 0) for r in [*results, verification] if r),
        },
        "scanner_runs": static.get("runs", []),
        "scanner_hits": len(static.get("findings", [])),
        "files_reviewed": [f["path"] for f in files],
        "skipped_files": state.get("skipped", []),
        # Lines GitHub accepts inline comments on; needed when publishing (Phase 6 publish).
        "diff_lines": {f["path"]: f.get("commentable_lines", []) for f in files},
    }
    db.flush()
    return run
