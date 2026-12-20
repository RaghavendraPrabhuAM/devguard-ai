"""Measure DevGuard's precision and recall on a labelled benchmark.

    python -m evaluation.run                 # deterministic: scanners + heuristic agents
    python -m evaluation.run --llm           # with Gemini agents (uses API quota)
    python -m evaluation.run --out report.md

Each file in evaluation/cases is reviewed as if a PR had added it. labels.json lists the
security issues each file really contains (CWE plus a text that locates the line); files with
an empty list are safe versions of the same code.

Matching: a finding is a TRUE POSITIVE when it is in the right file, has an equivalent CWE and
is within 2 lines of the labelled line. Any other security finding of severity medium or
higher is a FALSE POSITIVE. A label with no matching finding is a FALSE NEGATIVE.
Low/info findings and non-security categories (quality, performance) are reported but not
counted, because the benchmark doesn't label them.

Caveat: the Semgrep rules were written by the same project, so cases a rule was written for
are easy; recall on code you have never seen will be lower. The benchmark includes cases no
scanner rule covers (IDOR) to keep this honest.
"""

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.agents import ReviewInput, build_agents
from app.agents.cwe import same_cwe
from app.core.config import Settings, get_settings
from app.scanners import run_static_analysis
from app.services.pr_context import ChangedFile

HERE = Path(__file__).parent
CASES = HERE / "cases"
LANG = {".py": "python", ".js": "javascript", ".ts": "typescript"}
COUNTED = {"medium", "high", "critical"}


@dataclass
class CaseResult:
    name: str
    expected: list[dict]
    tp: list[str] = field(default_factory=list)
    fn: list[str] = field(default_factory=list)
    fp: list[str] = field(default_factory=list)
    other: list[str] = field(default_factory=list)


def changed_file(path: Path) -> ChangedFile:
    text = path.read_text(encoding="utf-8")
    lines = set(range(1, len(text.splitlines()) + 1))
    return ChangedFile(path=path.name, status="added", language=LANG.get(path.suffix),
                       patch=None, content=text, added_lines=lines,
                       commentable_lines=lines, additions=len(lines))  # fmt: skip


def evaluate(settings: Settings, use_llm: bool) -> tuple[list[CaseResult], bool]:
    labels = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
    agents = build_agents(settings, use_llm=use_llm)
    results = []
    for name, expected in labels.items():
        if name.startswith("_"):
            continue
        f = changed_file(CASES / name)
        static = run_static_analysis([f], settings)
        inp = ReviewInput(repo="eval/bench", pr_number=1, title=f"Add {name}", files=[f],
                          static=static)  # fmt: skip
        candidates = [c for a in agents.finders for c in a.run(inp).findings]
        findings = agents.verifier.run(inp, candidates).findings

        res = CaseResult(name, expected)
        lines = f.content.splitlines()
        matched: set[int] = set()
        for label in expected:
            line = next(i for i, ln in enumerate(lines, 1) if label["match"] in ln)
            hit = next(
                (i for i, fd in enumerate(findings) if i not in matched
                 and same_cwe(fd.cwe_id, label["cwe"])
                 and fd.start_line - 2 <= line <= fd.end_line + 2),
                None,
            )  # fmt: skip
            if hit is None:
                res.fn.append(f"{label['cwe']} line {line}")
            else:
                matched.add(hit)
                res.tp.append(f"{label['cwe']} line {line}")
        for i, fd in enumerate(findings):
            if i in matched:
                continue
            desc = f"{fd.severity.value} {fd.cwe_id or '-'} line {fd.start_line}: {fd.title}"
            is_security = fd.category.value == "security"
            if is_security and fd.severity.value in COUNTED:
                res.fp.append(desc)
            else:
                res.other.append(desc)
        results.append(res)
    return results, agents.simulated


def report(results: list[CaseResult], simulated: bool) -> str:
    tp = sum(len(r.tp) for r in results)
    fn = sum(len(r.fn) for r in results)
    fp = sum(len(r.fp) for r in results)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    safe = [r for r in results if not r.expected]
    by_cwe: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in results:
        for item in r.tp:
            by_cwe[item.split()[0]][0] += 1
        for item in r.fn:
            by_cwe[item.split()[0]][1] += 1

    out = [
        "# DevGuard evaluation",
        "",
        f"Mode: **{'simulated (scanners + heuristics)' if simulated else 'Gemini agents'}** · "
        f"{len(results)} files ({len(safe)} safe)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| True positives | {tp} |",
        f"| False negatives (missed) | {fn} |",
        f"| False positives (medium+ security on wrong line/file) | {fp} |",
        f"| Precision | {precision:.2f} |",
        f"| Recall | {recall:.2f} |",
        f"| Safe files with a medium+ security finding | "
        f"{sum(1 for r in safe if r.fp)} of {len(safe)} |",
        "",
        "## Recall by CWE",
        "",
        "| CWE | Found | Missed |",
        "|---|---|---|",
        *[f"| {c} | {v[0]} | {v[1]} |" for c, v in sorted(by_cwe.items())],
        "",
        "## Per file",
        "",
    ]
    for r in results:
        status = "ok" if not r.fn and not r.fp else "CHECK"
        out.append(f"- {status} `{r.name}`: TP {len(r.tp)}, FN {len(r.fn)}, FP {len(r.fp)}")
        out += [f"  - missed: {x}" for x in r.fn]
        out += [f"  - false positive: {x}" for x in r.fp]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="DevGuard precision/recall benchmark")
    parser.add_argument("--llm", action="store_true", help="use Gemini agents (needs a key)")
    parser.add_argument("--out", type=Path, help="write the Markdown report here")
    args = parser.parse_args()
    results, simulated = evaluate(get_settings(), use_llm=args.llm)
    text = report(results, simulated)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text.encode("ascii", "replace").decode())


if __name__ == "__main__":
    main()
