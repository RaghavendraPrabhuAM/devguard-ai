"""Unified-diff helpers.

GitHub's "list PR files" API returns each file's `patch` (the diff hunks). We parse it to know
exactly which lines of the new file were added or changed. This matters because:
- agents only review changed lines (plus context);
- the Verification Agent drops findings whose line numbers are not in the diff;
- GitHub only accepts inline review comments on lines that appear in the diff.
"""

import re
from dataclasses import dataclass, field

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FileDiff:
    added_lines: set[int] = field(default_factory=set)  # new-file line numbers with "+"
    context_lines: set[int] = field(default_factory=set)  # unchanged lines shown in hunks
    hunks: list[tuple[int, int]] = field(default_factory=list)  # (start, end) in the new file

    @property
    def commentable_lines(self) -> set[int]:
        return self.added_lines | self.context_lines


def parse_patch(patch: str | None) -> FileDiff:
    result = FileDiff()
    if not patch:
        return result
    new_line = 0
    hunk_start = None
    for raw in patch.splitlines():
        m = _HUNK.match(raw)
        if m:
            if hunk_start is not None:
                result.hunks.append((hunk_start, max(hunk_start, new_line - 1)))
            new_line = int(m.group(3))
            hunk_start = new_line
            continue
        if hunk_start is None or raw.startswith("\\"):  # "\ No newline at end of file"
            continue
        if raw.startswith("+"):
            result.added_lines.add(new_line)
            new_line += 1
        elif raw.startswith("-"):
            continue  # removed line: exists only in the old file
        else:
            result.context_lines.add(new_line)
            new_line += 1
    if hunk_start is not None:
        result.hunks.append((hunk_start, max(hunk_start, new_line - 1)))
    return result
