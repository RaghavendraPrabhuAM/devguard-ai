"""Publish human-approved findings to GitHub as ONE pull request review.

Rules:
- Only findings a user marked "approved" are posted. Nothing is ever posted automatically.
- The review uses event=COMMENT: DevGuard never approves or blocks a PR.
- Inline comments go on lines that are in the diff (GitHub rejects others); findings whose
  lines aren't commentable are listed in the review body instead.
- '@' is neutralised in model-written text so a finding can't ping people on GitHub.
- The commit must still be the PR head the review was made on, otherwise line numbers could
  point at the wrong code; the user is asked to re-run the review.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.integrations.github import GitHubClient
from app.models import Finding, FindingStatus, ReviewRun, User
from app.services import audit

ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵", "info": "⚪"}


class PublishError(Exception):
    pass


def _clean(text: str | None, limit: int = 3000) -> str:
    return (text or "").replace("@", "@\u200b")[:limit]


def comment_body(f: Finding) -> str:
    parts = [
        f"**{ICON[f.severity.value]} [{f.severity.value.upper()}] {_clean(f.title, 300)}**"
        f" · {f.category.value}" + (f" · {f.cwe_id}" if f.cwe_id else ""),
        "",
        _clean(f.description),
    ]
    if f.suggested_fix:
        parts += ["", "**Suggested fix:**", "```", _clean(f.suggested_fix).replace("```", "'''"),
                  "```"]  # fmt: skip
    evidence = []
    if f.scanner_rule_id:
        evidence.append(f"scanner rule `{f.scanner_rule_id}`")
    for ref in f.references[:2]:
        evidence.append(f"[{_clean(ref.get('title'), 100)}]({ref.get('url')})" if ref.get("url")
                        else _clean(ref.get("title"), 100))  # fmt: skip
    if evidence:
        parts += ["", "Evidence: " + ", ".join(evidence)]
    parts += ["", f"<sub>DevGuard AI · {f.agent} agent · confidence {f.confidence:.2f}</sub>"]
    return "\n".join(parts)


def publish_review(
    db: Session,
    settings: Settings,
    user: User,
    run: ReviewRun,
    finding_ids: list[uuid.UUID],
    client: GitHubClient,
) -> dict:
    pr = run.pull_request
    selected = [f for f in run.findings if f.id in set(finding_ids)]
    if not selected:
        raise PublishError("Select at least one finding")
    not_approved = [f for f in selected if f.status != FindingStatus.approved]
    if not_approved:
        raise PublishError("Only approved findings can be published")

    current = client.get_pull_request(pr.repository.full_name, pr.number)
    if current["head"]["sha"] != run.head_sha:
        raise PublishError("The PR has new commits since this review. Run a new review first.")

    diff_lines = {k: set(v) for k, v in (run.summary or {}).get("diff_lines", {}).items()}
    comments, in_body = [], []
    for f in selected:
        visible = sorted(n for n in diff_lines.get(f.file_path, set())
                         if f.start_line <= n <= f.end_line)  # fmt: skip
        if not visible:
            in_body.append(f)
            continue
        comment = {"path": f.file_path, "line": visible[-1], "side": "RIGHT",
                   "body": comment_body(f)}  # fmt: skip
        if visible[0] != visible[-1]:
            comment |= {"start_line": visible[0], "start_side": "RIGHT"}
        comments.append(comment)

    body = [f"**DevGuard AI** · {len(selected)} finding(s) approved by a reviewer."]
    for f in in_body:
        body += ["", f"`{f.file_path}:{f.start_line}`", comment_body(f)]
    response = client.create_review(
        pr.repository.full_name, pr.number, run.head_sha, "\n".join(body), comments
    )
    for f in selected:
        f.status = FindingStatus.published
        f.github_comment_id = response.get("id")
    audit.record(
        db,
        "review.publish",
        actor_user_id=user.id,
        actor_label="user",
        target_type="review_run",
        target_id=run.id,
        details={
            "pr": pr.number,
            "repository": pr.repository.full_name,
            "findings": [str(f.id) for f in selected],
            "github_review_id": response.get("id"),
        },
    )
    db.flush()
    return {"published": len(selected), "inline": len(comments), "url": response.get("html_url")}
