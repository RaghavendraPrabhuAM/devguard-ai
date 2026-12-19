"""Static analysis entry point: run_static_analysis(files, settings) -> StaticAnalysis.

1. Tree-sitter parses every supported file (in-process, fast, no execution).
2. Duplicate-block detection across the PR's files.
3. Semgrep (Python + JS/TS) and Bandit (Python) run in the sandbox.
4. Every hit is marked in_diff when it touches an added line, de-duplicated across tools,
   and sorted by severity.
A failing scanner never fails the review: its ScannerRun says "failed" and the agents are told
that scanner evidence is missing.
"""

import logging
import time

from app.core.config import Settings
from app.scanners import treesitter
from app.scanners.duplicates import SourceFile, find_duplicates
from app.scanners.models import (
    DuplicateBlock,
    FileStructure,
    FunctionInfo,
    ScannerFinding,
    ScannerRun,
    StaticAnalysis,
)
from app.scanners.sandbox import UnsafePath, resolve_mode, safe_relative_path, workspace
from app.scanners.tools import run_scanner
from app.services.pr_context import ChangedFile

logger = logging.getLogger(__name__)

__all__ = [
    "DuplicateBlock",
    "FileStructure",
    "FunctionInfo",
    "ScannerFinding",
    "ScannerRun",
    "StaticAnalysis",
    "parse_structures",
    "run_external_scanners",
    "run_static_analysis",
]

PYTHON = {"python"}
SEMGREP_LANGS = {"python", "javascript", "typescript", "tsx"}


def run_static_analysis(files: list[ChangedFile], settings: Settings) -> StaticAnalysis:
    """Both halves in one call (used by tests and simple callers)."""
    result = parse_structures(files)
    findings, runs = run_external_scanners(files, settings)
    result.findings, result.runs = findings, result.runs + runs
    return result


def parse_structures(files: list[ChangedFile]) -> StaticAnalysis:
    """Tree-sitter + duplicates: in-process, fast, never fails the review."""
    result = StaticAnalysis()
    files = [f for f in files if f.content is not None]
    started = time.monotonic()
    for f in files:
        if treesitter.supported(f.language):
            try:
                result.structures.append(
                    treesitter.analyse_source(f.path, f.language, f.content, f.added_lines)
                )
            except Exception as exc:  # a grammar bug must not kill the review
                logger.warning("tree-sitter failed on %s: %s", f.path, exc)
    result.duplicates = find_duplicates(
        [SourceFile(f.path, f.content, f.added_lines) for f in files]
    )
    result.runs.append(
        ScannerRun(
            tool="tree-sitter",
            status="ok",
            duration_ms=int((time.monotonic() - started) * 1000),
            findings=len(result.structures),
        )
    )
    return result


def run_external_scanners(
    files: list[ChangedFile], settings: Settings
) -> tuple[list[ScannerFinding], list[ScannerRun]]:
    """Semgrep + Bandit in the sandbox."""
    files = [f for f in files if f.content is not None]
    runs: list[ScannerRun] = []
    findings: list[ScannerFinding] = []
    mode = resolve_mode(settings)
    wanted = []
    if any(f.language in SEMGREP_LANGS for f in files):
        wanted.append("semgrep")
    if any(f.language in PYTHON for f in files):
        wanted.append("bandit")
    if mode == "off" or not wanted:
        for name in wanted or ["semgrep", "bandit"]:
            runs.append(ScannerRun(tool=name, status="skipped", detail=f"mode={mode}"))
        return findings, runs

    safe_files = {}
    for f in files:
        try:
            safe_relative_path(f.path)
            safe_files[f.path] = f.content
        except UnsafePath:
            logger.warning("Skipping unsafe path from PR: %r", f.path)

    with workspace(safe_files) as ws:
        for name in wanted:
            hits, run = run_scanner(name, settings, mode, ws)
            findings.extend(hits)
            runs.append(run)

    added = {f.path: f.added_lines for f in files}
    for hit in findings:
        lines = added.get(hit.file_path, set())
        hit.in_diff = any(hit.start_line <= ln <= hit.end_line for ln in lines)
    return _dedupe(findings), runs


def _dedupe(findings: list[ScannerFinding]) -> list[ScannerFinding]:
    """Semgrep and Bandit often flag the same line for the same CWE; keep the stronger one."""
    best: dict[tuple, ScannerFinding] = {}
    for f in findings:
        key = (f.file_path, f.start_line, f.cwe or f.rule_id)
        current = best.get(key)
        if current is None or f.severity.rank > current.severity.rank:
            if current is not None:
                f.message = f"{f.message} (also reported by {current.tool}: {current.rule_id})"
            best[key] = f
    return sorted(
        best.values(), key=lambda f: (-f.severity.rank, not f.in_diff, f.file_path, f.start_line)
    )
