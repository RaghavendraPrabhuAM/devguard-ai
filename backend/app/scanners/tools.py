"""Semgrep and Bandit: build the command line, run it in the sandbox, normalise the JSON."""

import json
import logging
import re
from pathlib import Path

from app.core.config import Settings
from app.models.enums import Severity
from app.scanners.models import ScannerFinding, ScannerRun
from app.scanners.sandbox import run_tool

logger = logging.getLogger(__name__)

SEMGREP_SEVERITY = {"ERROR": Severity.high, "WARNING": Severity.medium, "INFO": Severity.low}
BANDIT_SEVERITY = {"HIGH": Severity.high, "MEDIUM": Severity.medium, "LOW": Severity.low}
_CWE = re.compile(r"CWE-(\d+)")


def _norm_path(path: str) -> str:
    path = path.replace("\\", "/")
    for prefix in ("/src/", "./"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path


def _cwe(value) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if value is None:
        return None
    m = _CWE.search(str(value))
    return f"CWE-{m.group(1)}" if m else None


# ---------------------------------------------------------------- semgrep
def semgrep_args() -> list[str]:
    return [
        "scan", "--config", "/rules/devguard.yml", "--json", "--quiet",
        "--metrics=off", "--disable-version-check", "--no-git-ignore",
        "--timeout", "30", "--max-target-bytes", "1000000", ".",
    ]  # fmt: skip


class ScannerConfigError(ValueError):
    pass


def parse_semgrep(output: str) -> list[ScannerFinding]:
    data = json.loads(output)
    # A broken rule file makes Semgrep exit "successfully" with zero results and the problem
    # only in `errors`. Treat that as a failed scan, never as "no vulnerabilities".
    for err in data.get("errors", []):
        kind = str(err.get("type", "")).lower()
        if err.get("level") == "error" and ("rule" in kind or "config" in kind or not kind):
            raise ScannerConfigError(str(err.get("message", "semgrep error"))[:300])
    findings = []
    for r in data.get("results", []):
        extra = r.get("extra", {})
        meta = extra.get("metadata", {})
        check_id = r.get("check_id", "")
        findings.append(
            ScannerFinding(
                tool="semgrep",
                rule_id=check_id.rsplit(".", 1)[-1],
                severity=SEMGREP_SEVERITY.get(extra.get("severity", ""), Severity.medium),
                confidence=str(meta.get("confidence", "medium")).lower(),
                file_path=_norm_path(r.get("path", "")),
                start_line=r.get("start", {}).get("line", 1),
                end_line=r.get("end", {}).get("line", r.get("start", {}).get("line", 1)),
                message=extra.get("message", "")[:1000],
                cwe=_cwe(meta.get("cwe")),
                owasp=(meta.get("owasp") if isinstance(meta.get("owasp"), str) else None),
                snippet=(extra.get("lines") or "")[:1000] or None,
            )
        )
    return findings


# ---------------------------------------------------------------- bandit
def bandit_args() -> list[str]:
    # -r . : recurse; -f json : machine output; -q : no banner; --exit-zero : issues != error
    return ["-r", ".", "-f", "json", "-q", "--exit-zero"]


def parse_bandit(output: str) -> list[ScannerFinding]:
    data = json.loads(output)
    findings = []
    for r in data.get("results", []):
        line_range = r.get("line_range") or [r.get("line_number", 1)]
        cwe = (r.get("issue_cwe") or {}).get("id")
        findings.append(
            ScannerFinding(
                tool="bandit",
                rule_id=f"{r.get('test_id', '')}:{r.get('test_name', '')}",
                severity=BANDIT_SEVERITY.get(r.get("issue_severity", ""), Severity.low),
                confidence=str(r.get("issue_confidence", "MEDIUM")).lower(),
                file_path=_norm_path(r.get("filename", "")),
                start_line=r.get("line_number", line_range[0]),
                end_line=max(line_range),
                message=r.get("issue_text", "")[:1000],
                cwe=f"CWE-{cwe}" if cwe else None,
                snippet=(r.get("code") or "")[:1000] or None,
            )
        )
    return findings


# ---------------------------------------------------------------- runner
def run_scanner(
    name: str, settings: Settings, mode: str, ws: Path
) -> tuple[list[ScannerFinding], ScannerRun]:
    if name == "semgrep":
        result = run_tool(settings, mode, ws, "semgrep", semgrep_args(), uses_rules=True)
        parse = parse_semgrep
    else:
        result = run_tool(settings, mode, ws, "bandit", bandit_args())
        parse = parse_bandit
    if result.timed_out:
        return [], ScannerRun(tool=name, status="timeout", duration_ms=result.duration_ms)
    try:
        findings = parse(result.stdout)
    except ScannerConfigError as exc:
        return [], ScannerRun(
            tool=name, status="failed", detail=f"rule error: {exc}", duration_ms=result.duration_ms
        )
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("%s produced unreadable output (rc=%s): %s", name, result.returncode,
                       result.stderr[-300:])  # fmt: skip
        detail = result.stderr.strip().splitlines()[-1][:300] if result.stderr.strip() else ""
        return [], ScannerRun(
            tool=name, status="failed", detail=detail or type(exc).__name__,
            duration_ms=result.duration_ms,
        )  # fmt: skip
    return findings, ScannerRun(
        tool=name, status="ok", duration_ms=result.duration_ms, findings=len(findings),
        detail=f"mode={mode}",
    )  # fmt: skip
