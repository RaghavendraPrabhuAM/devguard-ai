"""Review Verification agent: the last line of defence against noise and hallucination.

Step 1 (always, deterministic):
  - drop findings on lines that are not in the PR diff (we review the change, not the repo)
  - merge duplicates (same file, overlapping lines, same category or CWE) across agents
  - score evidence: scanner-backed claims gain confidence; unsupported LLM-only claims lose
    severity (critical without a scanner hit is capped at high)
Step 2 (when an LLM is configured): the model sees every surviving candidate next to the code
  and may drop it, or move severity by at most one level, with a one-line reason.
Step 3: drop anything under the confidence floor and rank by severity, then confidence.
"""

import hashlib
import json
import logging
import time

from app.agents.base import SECURITY_PREAMBLE, SIMULATED_MODEL
from app.agents.context import ReviewInput, numbered
from app.agents.cwe import is_generic, same_cwe
from app.agents.llm import LLM, LLMError
from app.agents.schemas import AgentRunResult, CandidateFinding, LLMVerification
from app.models.enums import FindingCategory, Severity

logger = logging.getLogger(__name__)

ORDER = [Severity.info, Severity.low, Severity.medium, Severity.high, Severity.critical]
CONFIDENCE_FLOOR = 0.3

FOCUS = """Your specialty: VERIFYING other reviewers' findings. For each candidate decide:
- keep=false if the code shown does not actually have the problem, the line numbers don't
  match the claim, it is a duplicate of another candidate, or it is pure style opinion.
- severity: keep it, or move it up/down ONE level if clearly mis-rated.
- confidence: 0..1 that a senior engineer would agree.
Be strict: a short list of real problems is worth more than a long list of maybes.
Every candidate id must appear exactly once in `verdicts`."""


def _shift(sev: Severity, steps: int) -> Severity:
    i = max(0, min(len(ORDER) - 1, ORDER.index(sev) + steps))
    return ORDER[i]


def fingerprint(f: CandidateFinding) -> str:
    """Stable across runs: lets the dashboard show 'still present' / 'fixed' over pushes."""
    code = " ".join(f.code_snippet.split())[:300]
    key = f"{f.file_path}|{f.category.value}|{f.cwe_id or ''}|{f.title.lower()[:60]}|{code}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


class VerificationAgent:
    name = "verification"

    def __init__(self, llm: LLM | None) -> None:
        self.llm = llm

    # ------------------------------------------------------------------ deterministic
    def check_lines(self, inp: ReviewInput, items: list[CandidateFinding]):
        kept, dropped = [], []
        for f in items:
            changed = inp.file(f.file_path)
            visible = changed.commentable_lines if changed else set()
            if changed and any(f.start_line <= n <= f.end_line for n in visible):
                kept.append(f)
            else:
                dropped.append((f, "lines are not part of this PR's diff"))
        return kept, dropped

    def merge_duplicates(self, items: list[CandidateFinding]):
        items = sorted(items, key=lambda f: (-f.severity.rank, -f.confidence))
        kept: list[CandidateFinding] = []
        dropped = []
        for f in items:
            twin = next((k for k in kept if _same_issue(k, f)), None)
            if twin is None:
                kept.append(f)
                continue
            agents = set(twin.evidence.get("also_reported_by", [])) | {f.agent}
            twin.evidence["also_reported_by"] = sorted(agents - {twin.agent})
            twin.confidence = min(1.0, twin.confidence + 0.05)  # independent agreement
            if not twin.cwe_id or (is_generic(twin.cwe_id) and f.cwe_id):
                twin.cwe_id = f.cwe_id  # keep the most specific CWE
            twin.scanner_rule_id = twin.scanner_rule_id or f.scanner_rule_id
            dropped.append((f, f"duplicate of {twin.agent}: {twin.title}"))
        return kept, dropped

    def score_evidence(self, f: CandidateFinding) -> None:
        source = f.evidence.get("reasoning_source")
        has_scanner = bool(f.scanner_rule_id or f.evidence.get("scanner"))
        if has_scanner:
            f.confidence = min(1.0, f.confidence + 0.15)
        elif source in ("tree-sitter", "heuristic", "duplicate-hash"):
            f.confidence = min(1.0, f.confidence + 0.05)
        elif source == "llm":
            claimed = (f.evidence.get("claimed_evidence") or "").strip()
            if f.severity == Severity.critical:
                f.severity = Severity.high  # extraordinary claims need scanner evidence
                f.evidence["severity_capped"] = "critical requires scanner evidence"
            if not claimed and f.confidence < 0.5:
                f.severity = _shift(f.severity, -1)
                f.evidence["severity_lowered"] = "no supporting evidence given"
        if not f.in_diff:
            f.confidence *= 0.8  # on a context line, not an added one

    # ------------------------------------------------------------------ main
    def run(self, inp: ReviewInput, candidates: list[CandidateFinding]):
        started = time.monotonic()
        items, dropped = self.check_lines(inp, candidates)
        items, dups = self.merge_duplicates(items)
        dropped += dups
        for f in items:
            self.score_evidence(f)
        for i, f in enumerate(items, start=1):
            f.id = f"F{i}"

        result = AgentRunResult(
            agent=self.name,
            status="succeeded",
            model=SIMULATED_MODEL if self.llm is None else self.llm.model,
        )
        if self.llm is not None and items:
            try:
                resp = self.llm.generate(
                    system=SECURITY_PREAMBLE.replace("{nonce}", inp.nonce) + "\n\n" + FOCUS,
                    prompt=self._prompt(inp, items),
                    schema=LLMVerification,
                    agent=self.name,
                )
                items, llm_dropped = self._apply(items, resp.parsed)
                dropped += llm_dropped
                result.input_tokens, result.output_tokens = resp.input_tokens, resp.output_tokens
                result.attempts = resp.attempts
            except LLMError as exc:
                # Verification by model failed: keep the deterministic result, say so.
                logger.warning("Verification LLM failed: %s", exc)
                result.error = f"LLM verification unavailable ({exc}); deterministic checks only"
        else:
            result.attempts = 1

        final = []
        for f in items:
            if f.confidence < CONFIDENCE_FLOOR:
                dropped.append((f, f"confidence {f.confidence:.2f} below {CONFIDENCE_FLOOR}"))
                continue
            f.confidence = round(f.confidence, 2)
            f.evidence["fingerprint"] = fingerprint(f)
            final.append(f)
        final.sort(key=lambda f: (-f.severity.rank, -f.confidence, f.file_path, f.start_line))
        result.findings = final
        result.dropped = len(dropped)
        result.latency_ms = int((time.monotonic() - started) * 1000)
        self.dropped_reasons = [
            {"title": f.title, "agent": f.agent, "reason": r} for f, r in dropped
        ]
        return result

    def _prompt(self, inp: ReviewInput, items: list[CandidateFinding]) -> str:
        blocks = []
        for f in items:
            changed = inp.file(f.file_path)
            code = numbered(changed.content or "", f.start_line - 3, f.end_line + 3)
            claim = {
                "id": f.id,
                "agent": f.agent,
                "severity": f.severity.value,
                "title": f.title,
                "description": f.description[:600],
                "cwe": f.cwe_id,
                "scanner": f.scanner_rule_id,
                "lines": [f.start_line, f.end_line],
            }
            blocks.append(
                f"Candidate {json.dumps(claim)}\n<<<UNTRUSTED_CODE_{inp.nonce} "
                f"path={f.file_path}>>>\n{code}\n<<<END_UNTRUSTED_CODE_{inp.nonce}>>>"
            )
        return "Candidates to verify:\n\n" + "\n\n".join(blocks)

    def _apply(self, items: list[CandidateFinding], parsed: LLMVerification):
        verdicts = {v.id: v for v in parsed.verdicts}
        kept, dropped = [], []
        for f in items:
            v = verdicts.get(f.id)
            if v is None:  # the model skipped it: keep, unchanged
                kept.append(f)
                continue
            if not v.keep or (v.duplicate_of and v.duplicate_of != f.id):
                dropped.append((f, f"verifier: {v.reason[:200]}"))
                continue
            proposed = Severity(v.severity)
            delta = max(-1, min(1, proposed.rank - f.severity.rank))  # at most one level
            if f.scanner_rule_id is None and f.severity != Severity.critical and delta > 0:
                delta = 0  # no upgrades without scanner evidence
            f.severity = _shift(f.severity, delta)
            f.confidence = round((f.confidence + v.confidence) / 2, 3)
            f.evidence["verifier"] = v.reason[:300]
            kept.append(f)
        return kept, dropped


def _same_issue(a: CandidateFinding, b: CandidateFinding) -> bool:
    if a.file_path != b.file_path:
        return False
    if a.start_line > b.end_line + 1 or b.start_line > a.end_line + 1:
        return False
    if a.cwe_id and b.cwe_id:
        if same_cwe(a.cwe_id, b.cwe_id):
            return True
        # Two scanners flagging the same line under different CWE labels (or one of them a
        # catch-all like CWE-20) is almost always one issue, e.g. Bandit's CWE-78 for eval().
        both_scanner = bool(a.scanner_rule_id and b.scanner_rule_id)
        return (
            a.category == b.category == FindingCategory.security
            and a.start_line == b.start_line
            and (both_scanner or is_generic(a.cwe_id) or is_generic(b.cwe_id))
        )
    return a.category == b.category
