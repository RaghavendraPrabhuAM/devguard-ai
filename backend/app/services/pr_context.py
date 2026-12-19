"""Fetch everything the review needs about one PR, as plain data.

PR code is UNTRUSTED. This module only downloads text and parses diffs; it never writes the
code to an executable location, imports it, or runs it.
"""

import fnmatch
import logging
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from app.core.config import Settings
from app.integrations.github import GitHubClient, parse_patch

logger = logging.getLogger(__name__)

LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".go": "go",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".rs": "rust",
    ".kt": "kotlin",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".sql": "sql",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".tf": "hcl",
    ".sh": "bash",
}
SKIP_PATTERNS = [
    "*.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "uv.lock",
    "*.min.js", "*.min.css", "*.map", "*.svg", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.ico",
    "*.pdf", "*.zip", "*.woff", "*.woff2", "*.ttf",
    "vendor/*", "*/vendor/*", "node_modules/*", "*/node_modules/*", "dist/*", "build/*",
    "*_pb2.py", "*.generated.*",
]  # fmt: skip


@dataclass
class ChangedFile:
    path: str
    status: str
    language: str | None
    patch: str | None
    content: str | None  # full new version of the file (None if removed/skipped)
    added_lines: set[int] = field(default_factory=set)
    commentable_lines: set[int] = field(default_factory=set)
    hunks: list[tuple[int, int]] = field(default_factory=list)
    additions: int = 0
    deletions: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "status": self.status,
            "language": self.language,
            "patch": self.patch,
            "content": self.content,
            "added_lines": sorted(self.added_lines),
            "commentable_lines": sorted(self.commentable_lines),
            "hunks": self.hunks,
            "additions": self.additions,
            "deletions": self.deletions,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ChangedFile":
        return cls(
            path=d["path"],
            status=d["status"],
            language=d.get("language"),
            patch=d.get("patch"),
            content=d.get("content"),
            added_lines=set(d.get("added_lines", [])),
            commentable_lines=set(d.get("commentable_lines", [])),
            hunks=[tuple(h) for h in d.get("hunks", [])],
            additions=d.get("additions", 0),
            deletions=d.get("deletions", 0),
        )


@dataclass
class PRContext:
    full_name: str
    number: int
    title: str
    body: str
    author: str | None
    head_sha: str
    base_sha: str | None
    head_ref: str | None
    base_ref: str | None
    html_url: str | None
    draft: bool
    files: list[ChangedFile] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)

    @property
    def reviewable_files(self) -> list[ChangedFile]:
        return [f for f in self.files if f.content is not None and f.language]


def detect_language(path: str) -> str | None:
    name = PurePosixPath(path).name
    if name == "Dockerfile" or name.startswith("Dockerfile."):
        return "dockerfile"
    return LANGUAGES.get(PurePosixPath(path).suffix.lower())


def should_skip(path: str) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in SKIP_PATTERNS)


def fetch_pr_context(client: GitHubClient, settings: Settings, full_name: str, number: int):
    pr = client.get_pull_request(full_name, number)
    ctx = PRContext(
        full_name=full_name,
        number=number,
        title=pr.get("title", ""),
        body=(pr.get("body") or "")[:5000],
        author=(pr.get("user") or {}).get("login"),
        head_sha=pr["head"]["sha"],
        base_sha=(pr.get("base") or {}).get("sha"),
        head_ref=pr["head"].get("ref"),
        base_ref=(pr.get("base") or {}).get("ref"),
        html_url=pr.get("html_url"),
        draft=bool(pr.get("draft")),
    )
    files = client.list_pull_request_files(full_name, number, limit=settings.max_pr_files + 50)
    for f in files:
        reason = _skip_reason(f, settings, len(ctx.files))
        if reason:
            ctx.skipped.append({"path": f.filename, "reason": reason})
            continue
        raw = client.get_file_content(full_name, f.filename, ctx.head_sha)
        content = _decode_text(raw, settings.max_file_bytes)
        if content is None:
            ctx.skipped.append({"path": f.filename, "reason": "binary, missing or too large"})
            continue
        diff = parse_patch(f.patch)
        ctx.files.append(
            ChangedFile(
                path=f.filename,
                status=f.status,
                language=detect_language(f.filename),
                patch=f.patch,
                content=content,
                added_lines=diff.added_lines,
                commentable_lines=diff.commentable_lines,
                hunks=diff.hunks,
                additions=f.additions,
                deletions=f.deletions,
            )
        )
    logger.info(
        "Fetched PR %s#%d: %d files, %d skipped",
        full_name,
        number,
        len(ctx.files),
        len(ctx.skipped),
    )
    return ctx


def _skip_reason(f, settings: Settings, kept: int) -> str | None:
    if f.status == "removed":
        return "file removed"
    if should_skip(f.filename):
        return "generated, vendored or binary file"
    if detect_language(f.filename) is None:
        return "unsupported file type"
    if f.patch is None:
        return "no textual diff (binary or too large)"
    if kept >= settings.max_pr_files:
        return f"over the {settings.max_pr_files}-file limit"
    return None


def _decode_text(raw: bytes | None, max_bytes: int) -> str | None:
    if raw is None or len(raw) > max_bytes or b"\x00" in raw[:8000]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")
