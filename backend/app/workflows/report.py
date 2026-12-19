"""Markdown report for a finished review (shown in the dashboard and used as the GitHub review
body when findings are published)."""

from typing import Any

from app.models.enums import Severity

ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵", "info": "⚪"}


def severity_counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = {s.value: 0 for s in Severity}
    for f in findings:
        counts[f["severity"]] += 1
    return counts


def build_report(state: dict[str, Any]) -> str:
    findings = (state.get("verification") or {}).get("findings", [])
    results = state.get("agent_results", [])
    tests = sum(len(r.get("tests", [])) for r in results)
    files = state.get("files", [])
    counts = severity_counts(findings)
    runs = (state.get("static") or {}).get("runs", [])

    lines = [f"## DevGuard AI review: {state.get('repo')}#{state.get('pr_number')}", ""]
    if state.get("simulated"):
        lines += [
            "> **Simulated mode:** no Gemini API key is configured, so findings come from "
            "scanners and deterministic heuristics, not from AI reasoning.",
            "",
        ]
    if not files:
        lines += ["No supported source files changed in this PR, so there was nothing to review."]
        return "\n".join(lines)

    lines += [
        f"Reviewed **{len(files)}** file(s). "
        + " · ".join(f"{ICON[k]} {k}: **{v}**" for k, v in counts.items() if v)
        + (f" · {tests} test suggestion(s)" if tests else ""),
        "",
    ]
    failed = [r for r in runs if r.get("status") in ("failed", "timeout")]
    failed_agents = [r["agent"] for r in results if r.get("status") == "failed"]
    if failed or failed_agents:
        lines += [
            "> ⚠️ Partial review: "
            + ", ".join([f"scanner {r['tool']} {r['status']}" for r in failed]
                        + [f"agent {a} failed" for a in failed_agents]),
            "",
        ]  # fmt: skip
    if not findings:
        lines += ["✅ No issues found in the changed code."]
        return "\n".join(lines)

    lines += ["| Severity | Finding | Location | Agent |", "|---|---|---|---|"]
    for f in findings:
        title = f["title"].replace("|", "\\|")
        cwe = f" ({f['cwe_id']})" if f.get("cwe_id") else ""
        lines.append(
            f"| {ICON[f['severity']]} {f['severity']} | {title}{cwe} | "
            f"`{f['file_path']}:{f['start_line']}` | {f['agent']} |"
        )
    return "\n".join(lines)
