"""Create a demo review without a GitHub App: python -m app.demo [--email you@example.com]

It adds the repository "devguard-demo/vulnerable-shop" to your account with one pull request
that introduces deliberately vulnerable Python and JavaScript (app/demo_data). The review runs
through the real workflow (scanners, agents, verification, RAG); only GitHub itself is
replaced by an in-memory stand-in, so nothing is fetched from or posted to github.com.

The PR does not exist on GitHub: publishing findings from it is refused (no installation).
"""

import argparse
import base64
import hashlib
from pathlib import Path

import httpx2 as httpx
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import get_sessionmaker
from app.integrations.github import GitHubClient
from app.models import ReviewTrigger, User
from app.services import repositories as repo_service
from app.services import reviews as review_service
from app.services.review_runner import run_review

REPO = "devguard-demo/vulnerable-shop"
PR_NUMBER = 1
DATA = Path(__file__).parent / "demo_data"
FILES = {
    "shop/users.py": DATA / "vulnerable_app.py.txt",
    "web/api.js": DATA / "vulnerable_api.js.txt",
}


def _files() -> dict[str, str]:
    return {name: path.read_text(encoding="utf-8") for name, path in FILES.items()}


def _head_sha(files: dict[str, str]) -> str:
    data = "".join(files.values()).encode()
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()  # a commit-like id


def _pr(files: dict[str, str]) -> dict:
    return {
        "number": PR_NUMBER,
        "title": "Add user search and file download (demo)",
        "body": "Demo pull request with deliberately vulnerable code.",
        "state": "open",
        "draft": False,
        "html_url": None,
        "user": {"login": "demo-dev"},
        "head": {"sha": _head_sha(files), "ref": "feature/search"},
        "base": {"sha": "0" * 40, "ref": "main"},
    }


def _handler(request: httpx.Request) -> httpx.Response:
    files = _files()
    path = request.url.path
    if path.endswith(f"/pulls/{PR_NUMBER}/files"):
        out = []
        for name, text in files.items():
            lines = text.splitlines()
            patch = f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + ln for ln in lines)
            out.append({"filename": name, "status": "added", "additions": len(lines),
                        "deletions": 0, "patch": patch})  # fmt: skip
        return httpx.Response(200, json=out)
    if path.endswith(f"/pulls/{PR_NUMBER}"):
        return httpx.Response(200, json=_pr(files))
    if "/contents/" in path:
        name = path.split("/contents/", 1)[1]
        if name in files:
            content = base64.b64encode(files[name].encode()).decode()
            return httpx.Response(200, json={"encoding": "base64", "content": content})
    return httpx.Response(404, json={"message": "not part of the demo"})


def demo_client_factory(settings, repo) -> GitHubClient:
    transport = httpx.MockTransport(_handler)
    return GitHubClient(settings, token="demo", transport=transport)  # noqa: S106 (fake)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", help="DevGuard account to add the demo to (default: first)")
    args = parser.parse_args()
    settings = get_settings()
    sessions = get_sessionmaker()

    with sessions() as db:
        stmt = select(User).order_by(User.created_at)
        if args.email:
            stmt = select(User).where(User.email == args.email.lower())
        user = db.scalars(stmt).first()
        if user is None:
            raise SystemExit("No such user: register in the dashboard first")
        repo = repo_service.get_repository_by_full_name(db, REPO)
        if repo is None:
            repo = repo_service.create_repository(db, user, REPO)
        files = _files()
        pr = repo_service.upsert_pull_request(
            db, repo, PR_NUMBER, title=_pr(files)["title"], head_sha=_head_sha(files)
        )
        run = review_service.create_review_run(db, pr, ReviewTrigger.manual)
        db.commit()
        run_id = run.id

    print(f"Reviewing {REPO}#{PR_NUMBER} for {user.email} (run {run_id}) ...")
    status = run_review(run_id, session_factory=sessions, client_factory=demo_client_factory,
                        settings=settings)  # fmt: skip
    print(f"Review {status}: open {settings.frontend_url}/reviews/{run_id}")


if __name__ == "__main__":
    main()
