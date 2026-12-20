"""Structured outputs.

`LLM*` models are the JSON schemas the model must fill (passed to Gemini as response_schema).
They are deliberately small and flat: fewer fields = fewer ways to hallucinate.
`CandidateFinding` is our internal, validated form, after the agent has checked the model's
claims against the real code (file exists, lines exist, snippet extracted from the file).
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import FindingCategory, Severity

SeverityLiteral = Literal["critical", "high", "medium", "low", "info"]


# ---------------------------------------------------------------- what the LLM returns
class LLMFinding(BaseModel):
    title: str = Field(description="Short, specific title, max 12 words")
    description: str = Field(description="What is wrong and why it matters, 1-4 sentences")
    severity: SeverityLiteral
    file_path: str = Field(description="Exactly as given in the input")
    start_line: int = Field(description="Line number in the NEW file")
    end_line: int
    suggested_fix: str = Field(default="", description="Corrected code or a concrete instruction")
    cwe_id: str = Field(default="", description="e.g. CWE-89, or empty")
    evidence: str = Field(
        default="",
        description="Scanner rule ids / analysis facts from the input that support this, "
        "e.g. 'semgrep:python-sql-injection-string-building'",
    )
    confidence: float = Field(ge=0, le=1, description="0..1, how sure you are")


class LLMFindings(BaseModel):
    findings: list[LLMFinding] = Field(default_factory=list)


class LLMTestSuggestion(BaseModel):
    file_path: str = Field(description="Path of the SOURCE file under test, exactly as given")
    target_function: str
    description: str = Field(description="What behaviour/edge case the test checks")
    test_code: str = Field(description="A complete pytest/jest test, never executed by DevGuard")
    framework: Literal["pytest", "jest", "vitest", "unittest", "other"] = "pytest"


class LLMTestSuggestions(BaseModel):
    tests: list[LLMTestSuggestion] = Field(default_factory=list)


class LLMVerdict(BaseModel):
    id: str = Field(description="The candidate id, e.g. F3")
    keep: bool
    severity: SeverityLiteral
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(description="One sentence: why kept, changed or dropped")
    duplicate_of: str = Field(default="", description="id of the finding this duplicates, or ''")


class LLMVerification(BaseModel):
    verdicts: list[LLMVerdict] = Field(default_factory=list)


# ---------------------------------------------------------------- internal, validated
class CandidateFinding(BaseModel):
    id: str = ""  # F1, F2... assigned before verification
    agent: str
    category: FindingCategory
    severity: Severity
    title: str
    description: str
    file_path: str
    start_line: int
    end_line: int
    code_snippet: str = ""
    suggested_fix: str = ""
    cwe_id: str | None = None
    scanner_rule_id: str | None = None
    evidence: dict = Field(default_factory=dict)
    references: list[dict] = Field(default_factory=list)
    confidence: float = 0.5
    in_diff: bool = True


class CandidateTest(BaseModel):
    file_path: str
    target_function: str | None
    description: str
    test_code: str
    framework: str = "pytest"


class AgentRunResult(BaseModel):
    agent: str
    status: Literal["succeeded", "failed", "skipped"]
    model: str
    findings: list[CandidateFinding] = Field(default_factory=list)
    tests: list[CandidateTest] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    attempts: int = 0
    error: str | None = None
    dropped: int = 0  # LLM claims rejected by validation (bad file/line)
