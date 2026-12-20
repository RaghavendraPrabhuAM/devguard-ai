"""A fake GitHub API (httpx MockTransport) and webhook payload builders for tests."""

import base64
import json
from typing import Any

import httpx2 as httpx

from app.core.config import Settings
from app.integrations.github import GitHubClient, compute_signature

WEBHOOK_SECRET = "test-webhook-secret"

VULNERABLE_PY = """import sqlite3


def get_user(conn, user_id):
    query = "SELECT * FROM users WHERE id = " + user_id
    return conn.execute(query).fetchone()
"""

PATCH_PY = """@@ -0,0 +1,6 @@
+import sqlite3
+
+
+def get_user(conn, user_id):
+    query = "SELECT * FROM users WHERE id = " + user_id
+    return conn.execute(query).fetchone()"""


def pr_payload(number: int = 7, sha: str = "a" * 40, draft: bool = False) -> dict[str, Any]:
    return {
        "number": number,
        "title": "Add user lookup",
        "body": "Adds get_user",
        "state": "open",
        "draft": draft,
        "html_url": f"https://github.com/acme/shop/pull/{number}",
        "user": {"login": "dev1"},
        "head": {"sha": sha, "ref": "feature"},
        "base": {"sha": "b" * 40, "ref": "main"},
    }


class FakeGitHub:
    """Routes requests to canned responses and records them."""

    def __init__(self, files: dict[str, str] | None = None) -> None:
        self.files = files if files is not None else {"app/users.py": VULNERABLE_PY}
        self.requests: list[httpx.Request] = []
        self.reviews_posted: list[dict[str, Any]] = []
        self.fail_next: list[int] = []  # status codes to return before succeeding

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_next:
            return httpx.Response(self.fail_next.pop(0), json={"message": "boom"})
        path = request.url.path
        if path.endswith("/access_tokens"):
            return httpx.Response(
                201, json={"token": "ghs_installation", "expires_at": "2099-01-01T00:00:00Z"}
            )
        if path.endswith("/pulls/7/files"):
            out = []
            for name, text in self.files.items():
                lines = text.splitlines()  # the whole file is new: every line is added
                patch = f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + ln for ln in lines)
                out.append(
                    {"filename": name, "status": "added", "additions": text.count("\n") + 1,
                     "deletions": 0, "patch": patch}
                )  # fmt: skip
            out.append({"filename": "package-lock.json", "status": "modified", "patch": "@@"})
            return httpx.Response(200, json=out)
        if path.endswith("/pulls/7/reviews") and request.method == "POST":
            body = json.loads(request.content)
            self.reviews_posted.append(body)
            return httpx.Response(200, json={"id": 555, "html_url": "https://github.com/r/1"})
        if path.endswith("/pulls/7"):
            return httpx.Response(200, json=pr_payload())
        if "/contents/" in path:
            name = path.split("/contents/", 1)[1]
            if name not in self.files:
                return httpx.Response(404, json={"message": "Not Found"})
            encoded = base64.b64encode(self.files[name].encode()).decode()
            return httpx.Response(200, json={"encoding": "base64", "content": encoded})
        if path == "/user":
            return httpx.Response(200, json={"id": 4242, "login": "octo", "name": "Octo Cat"})
        if path == "/user/emails":
            return httpx.Response(200, json=[{"email": "octo@example.com", "primary": True,
                                               "verified": True}])  # fmt: skip
        return httpx.Response(404, json={"message": f"no fake for {path}"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def client_factory(self):
        def factory(settings: Settings, repo) -> GitHubClient:
            return GitHubClient(
                settings, token="t", transport=self.transport(), sleep=lambda s: None
            )

        return factory


def signed_headers(event: str, body: bytes, delivery: str = "d-1", secret: str = WEBHOOK_SECRET):
    return {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": compute_signature(secret, body),
        "Content-Type": "application/json",
    }
