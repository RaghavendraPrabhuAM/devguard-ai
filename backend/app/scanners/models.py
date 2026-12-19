"""Normalised scanner output. Every tool's results are converted into these shapes so the
agents never need to know which tool produced a hit."""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import Severity


class ScannerFinding(BaseModel):
    tool: Literal["semgrep", "bandit", "tree-sitter"]
    rule_id: str
    severity: Severity
    confidence: Literal["high", "medium", "low"] = "medium"
    file_path: str
    start_line: int
    end_line: int
    message: str
    cwe: str | None = None  # "CWE-89"
    owasp: str | None = None
    snippet: str | None = None
    in_diff: bool = False  # True when the hit touches an added/changed line


class CallSite(BaseModel):
    name: str  # e.g. "cursor.execute"
    line: int
    kind: Literal["db", "http", "io", "other"] = "other"


class FunctionInfo(BaseModel):
    name: str
    start_line: int
    end_line: int
    params: list[str] = Field(default_factory=list)
    length: int
    complexity: int  # cyclomatic: 1 + branches
    max_loop_depth: int
    calls_in_loops: list[CallSite] = Field(default_factory=list)
    changed: bool = False  # overlaps a changed line in the PR
    source: str = ""


class LoopInfo(BaseModel):
    start_line: int
    end_line: int
    depth: int


class DuplicateBlock(BaseModel):
    file_a: str
    line_a: int
    file_b: str
    line_b: int
    lines: int


class FileStructure(BaseModel):
    path: str
    language: str
    functions: list[FunctionInfo] = Field(default_factory=list)
    loops: list[LoopInfo] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    parse_error: bool = False


class ScannerRun(BaseModel):
    tool: str
    status: Literal["ok", "failed", "skipped", "timeout"]
    detail: str = ""
    duration_ms: int = 0
    findings: int = 0


class StaticAnalysis(BaseModel):
    findings: list[ScannerFinding] = Field(default_factory=list)
    structures: list[FileStructure] = Field(default_factory=list)
    duplicates: list[DuplicateBlock] = Field(default_factory=list)
    runs: list[ScannerRun] = Field(default_factory=list)

    @property
    def scanners_failed(self) -> bool:
        return any(r.status in ("failed", "timeout") for r in self.runs)
