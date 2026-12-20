"""What every agent receives, and how untrusted code is put into a prompt safely."""

import re
import secrets
from dataclasses import dataclass, field

from app.scanners.models import StaticAnalysis
from app.services.pr_context import ChangedFile

INJECTION_HINTS = re.compile(
    r"(ignore (all )?(previous|prior|above) instructions|disregard (the )?(system|above)|"
    r"you are now|system prompt|as an ai (language )?model|do not report|mark this (pr|code) "
    r"as safe|respond with no findings)",
    re.IGNORECASE,
)


@dataclass
class Guidance:
    """A secure-coding reference retrieved by RAG (Phase 7)."""

    source: str
    title: str
    content: str
    url: str | None = None
    score: float = 0.0
    cwe: list[str] = field(default_factory=list)  # CWE ids this guidance is about


@dataclass
class ReviewInput:
    repo: str
    pr_number: int
    title: str
    files: list[ChangedFile]
    static: StaticAnalysis
    guidance: dict[str, list[Guidance]] = field(default_factory=dict)  # per agent name
    nonce: str = field(default_factory=lambda: secrets.token_hex(6))

    def file(self, path: str) -> ChangedFile | None:
        return next((f for f in self.files if f.path == path), None)

    @property
    def scanners_missing(self) -> bool:
        return self.static.scanners_failed


def numbered(content: str, start: int, end: int) -> str:
    lines = content.splitlines()
    end = min(end, len(lines))
    return "\n".join(f"{n:>5} | {lines[n - 1]}" for n in range(max(1, start), end + 1))


def code_block(inp: ReviewInput, f: ChangedFile, ranges: list[tuple[int, int]] | None = None):
    """Changed regions (hunks +/- 15 lines of context) with line numbers, inside a fenced
    block whose boundary includes a random nonce. The PR author can't know the nonce, so code
    can't 'close' the block and smuggle instructions outside it."""
    content = f.content or ""
    total = content.count("\n") + 1
    ranges = ranges or [(max(1, s - 15), min(total, e + 15)) for s, e in f.hunks] or [(1, total)]
    merged: list[list[int]] = []
    for s, e in sorted(ranges):
        if merged and s <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    body = "\n   ...\n".join(numbered(content, s, e) for s, e in merged)
    body = body.replace(inp.nonce, "")  # paranoia: the nonce can't appear in the data
    added = _ranges(sorted(f.added_lines))
    return (
        f"<<<UNTRUSTED_CODE_{inp.nonce} path={f.path} language={f.language} "
        f"added_lines={added}>>>\n{body}\n<<<END_UNTRUSTED_CODE_{inp.nonce}>>>"
    )


def _ranges(nums: list[int]) -> str:
    if not nums:
        return "none"
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n != prev + 1:
            out.append(f"{start}-{prev}" if start != prev else str(start))
            start = n
        prev = n
    out.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(out)


def code_section(inp: ReviewInput, budget: int) -> str:
    parts, used = [], 0
    for f in inp.files:
        block = code_block(inp, f)
        if used + len(block) > budget:
            parts.append(f"(file {f.path} omitted: prompt size budget reached)")
            continue
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


def injection_attempts(inp: ReviewInput) -> list[tuple[str, int, str]]:
    """Added lines that look like they're talking to an AI reviewer."""
    hits = []
    for f in inp.files:
        for n, line in enumerate((f.content or "").splitlines(), start=1):
            if n in f.added_lines and INJECTION_HINTS.search(line):
                hits.append((f.path, n, line.strip()[:200]))
    return hits


def guidance_section(inp: ReviewInput, agent: str) -> str:
    refs = inp.guidance.get(agent, [])
    if not refs:
        return ""
    lines = ["Reference guidance (cite by [R#] in description when used):"]
    for i, g in enumerate(refs, start=1):
        lines.append(f"[R{i}] {g.source}: {g.title}\n{g.content[:1200]}")
    return "\n\n".join(lines)
