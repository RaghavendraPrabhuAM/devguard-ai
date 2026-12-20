"""Duplicate-code detection: hash every window of N normalised lines and report repeats.

Normalising (strip whitespace, drop blank lines and comments) means re-indented copies still
match. Only windows that touch a changed line are reported, so we flag new duplication only.
"""

import hashlib
from dataclasses import dataclass

from app.scanners.models import DuplicateBlock

WINDOW = 6


@dataclass
class SourceFile:
    path: str
    content: str
    changed_lines: set[int]


def _normalised(content: str) -> list[tuple[int, str]]:
    out = []
    for number, line in enumerate(content.splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith(("#", "//", "/*", "*")) or s in ("{", "}", ")", "];", "});"):
            continue
        out.append((number, " ".join(s.split())))
    return out


def find_duplicates(files: list[SourceFile], window: int = WINDOW, limit: int = 20):
    seen: dict[str, tuple[str, int]] = {}
    found: list[DuplicateBlock] = []
    reported: set[tuple[str, int]] = set()
    for f in files:
        norm = _normalised(f.content)
        for i in range(len(norm) - window + 1):
            chunk = norm[i : i + window]
            if sum(len(text) for _, text in chunk) < 120:  # skip trivial boilerplate
                continue
            digest = hashlib.sha1(  # a fingerprint, not a security use
                "\n".join(text for _, text in chunk).encode(), usedforsecurity=False
            ).hexdigest()
            first_line, last_line = chunk[0][0], chunk[-1][0]
            if digest in seen:
                other_path, other_line = seen[digest]
                touches_change = any(first_line <= ln <= last_line for ln in f.changed_lines)
                key = (f.path, first_line)
                if touches_change and key not in reported and (other_path, other_line) != key:
                    reported.add(key)
                    found.append(
                        DuplicateBlock(
                            file_a=f.path,
                            line_a=first_line,
                            file_b=other_path,
                            line_b=other_line,
                            lines=window,
                        )
                    )
                    if len(found) >= limit:
                        return found
            else:
                seen[digest] = (f.path, first_line)
    return found
