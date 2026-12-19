"""Phase 3 unit tests: signatures, diff parsing, the GitHub client. No network, no DB."""

import json

import httpx2 as httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings
from app.integrations.github import GitHubClient, GitHubError, parse_patch, verify_signature
from app.integrations.github.auth import create_app_jwt, token_cache
from app.integrations.github.signature import compute_signature
from app.services.pr_context import detect_language, fetch_pr_context, should_skip
from tests.github_fakes import FakeGitHub, signed_headers

S = Settings(secret_key="x" * 40)


# ---------------------------------------------------------------- signatures
def test_signature_valid_and_tampered():
    body = b'{"action":"opened"}'
    sig = compute_signature("s3cret", body)
    assert verify_signature("s3cret", body, sig)
    assert not verify_signature("s3cret", body + b" ", sig)  # body changed
    assert not verify_signature("other", body, sig)  # wrong secret
    assert not verify_signature("s3cret", body, None)
    assert not verify_signature("s3cret", body, sig.replace("sha256=", "sha1="))
    assert not verify_signature(None, body, sig)  # no secret configured -> reject


# ---------------------------------------------------------------- diff parsing
def test_parse_patch_lines():
    patch = (
        "@@ -1,4 +1,5 @@\n"
        " import os\n"
        "-x = 1\n"
        "+x = 2\n"
        "+y = 3\n"
        " \n"
        " def f():\n"
        "@@ -20,2 +21,3 @@ def g():\n"
        "     a = 1\n"
        "+    b = 2\n"
        "     return a\n"
        "\\ No newline at end of file"
    )
    d = parse_patch(patch)
    assert d.added_lines == {2, 3, 22}
    assert d.context_lines == {1, 4, 5, 21, 23}
    assert d.hunks == [(1, 5), (21, 23)]
    assert parse_patch(None).added_lines == set()


# ---------------------------------------------------------------- client
def _client(fake: FakeGitHub, **kw) -> GitHubClient:
    return GitHubClient(S, token="t", transport=fake.transport(), sleep=lambda s: None, **kw)


def test_client_retries_then_succeeds():
    fake = FakeGitHub()
    fake.fail_next = [502, 429]
    pr = _client(fake).get_pull_request("acme/shop", 7)
    assert pr["number"] == 7
    assert len(fake.requests) == 3


def test_client_gives_up_and_raises():
    fake = FakeGitHub()
    fake.fail_next = [500] * 10
    with pytest.raises(GitHubError) as err:
        _client(fake, max_retries=2).get_pull_request("acme/shop", 7)
    assert err.value.status == 500
    assert len(fake.requests) == 3


def test_client_does_not_retry_404():
    fake = FakeGitHub()
    with pytest.raises(GitHubError) as err:
        _client(fake).get_pull_request("acme/shop", 999)
    assert err.value.status == 404 and len(fake.requests) == 1


def test_client_sends_required_headers():
    fake = FakeGitHub()
    _client(fake).get_pull_request("acme/shop", 7)
    h = fake.requests[0].headers
    assert h["user-agent"] == "DevGuard-AI"
    assert h["x-github-api-version"] == "2022-11-28"
    assert h["authorization"] == "Bearer t"


def test_client_rejects_path_tricks():
    with pytest.raises(ValueError):
        _client(FakeGitHub()).get_pull_request("acme/shop/../../admin", 1)


def test_pagination_follows_link_header():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        if "page=2" in str(req.url):
            return httpx.Response(200, json=[{"filename": "b.py", "status": "added"}])
        return httpx.Response(
            200,
            json=[{"filename": "a.py", "status": "added"}],
            headers={"Link": '<https://api.github.com/repos/a/b/pulls/1/files?page=2>; rel="next"'},
        )

    client = GitHubClient(S, transport=httpx.MockTransport(handler))
    files = client.list_pull_request_files("a/b", 1)
    assert [f.filename for f in files] == ["a.py", "b.py"]


def test_file_content_decoding_and_missing():
    client = _client(FakeGitHub())
    assert b"SELECT" in client.get_file_content("acme/shop", "app/users.py", "abc")
    assert client.get_file_content("acme/shop", "nope.py", "abc") is None


# ---------------------------------------------------------------- app auth
@pytest.fixture
def rsa_settings():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    escaped = pem.replace("\n", "\\n")  # as it would be written in .env
    return Settings(secret_key="x" * 40, github_app_id="123", github_app_private_key=escaped), key


def test_app_jwt_is_rs256_and_short_lived(rsa_settings):
    settings, key = rsa_settings
    token = create_app_jwt(settings, now=1_000_000)
    claims = jwt.decode(
        token, key.public_key(), algorithms=["RS256"], options={"verify_exp": False}
    )
    assert claims["iss"] == "123"
    assert claims["exp"] - claims["iat"] <= 600  # GitHub's 10-minute maximum


def test_installation_token_is_minted_once_and_cached(rsa_settings):
    settings, _ = rsa_settings
    fake = FakeGitHub()
    kwargs = {"transport": fake.transport(), "sleep": lambda s: None}
    c1 = GitHubClient.for_installation(settings, 98765, **kwargs)
    c2 = GitHubClient.for_installation(settings, 98765, **kwargs)
    minted = [r for r in fake.requests if r.url.path.endswith("/access_tokens")]
    assert len(minted) == 1
    assert minted[0].headers["authorization"].startswith("Bearer ey")  # the App JWT
    assert c1._http.headers["authorization"] == c2._http.headers["authorization"]
    assert token_cache.get(98765) == "ghs_installation"


# ---------------------------------------------------------------- PR context
def test_fetch_pr_context_skips_lockfiles_and_reads_content():
    ctx = fetch_pr_context(_client(FakeGitHub()), S, "acme/shop", 7)
    assert [f.path for f in ctx.files] == ["app/users.py"]
    assert ctx.files[0].language == "python"
    assert ctx.files[0].added_lines == {1, 2, 3, 4, 5, 6}
    assert {"path": "package-lock.json", "reason": "generated, vendored or binary file"} in (
        ctx.skipped
    )
    assert ctx.head_sha == "a" * 40


def test_language_and_skip_rules():
    assert detect_language("src/App.tsx") == "tsx"
    assert detect_language("Dockerfile") == "dockerfile"
    assert detect_language("README.md") is None
    assert should_skip("web/node_modules/x/index.js")
    assert should_skip("static/app.min.js")
    assert not should_skip("app/main.py")


# ---------------------------------------------------------------- webhook endpoint (no DB)
def test_webhook_rejects_bad_signature(client):
    body = json.dumps({"zen": "hi"}).encode()
    headers = signed_headers("ping", body, secret="wrong-secret")
    from app.core.config import get_settings

    client.app.dependency_overrides[get_settings] = lambda: Settings(
        secret_key="x" * 40, github_webhook_secret="test-webhook-secret"
    )
    assert client.post("/api/v1/webhooks/github", content=body, headers=headers).status_code == 401


def test_webhook_refuses_when_secret_not_configured(client):
    from app.core.config import get_settings

    client.app.dependency_overrides[get_settings] = lambda: Settings(secret_key="x" * 40)
    body = b"{}"
    resp = client.post(
        "/api/v1/webhooks/github", content=body, headers=signed_headers("ping", body)
    )
    assert resp.status_code == 503


def test_github_status_reveals_no_secrets(client):
    from app.core.config import get_settings

    client.app.dependency_overrides[get_settings] = lambda: Settings(
        secret_key="x" * 40, github_client_id="cid", github_client_secret="topsecret"
    )
    body = client.get("/api/v1/github/status").json()
    assert body["oauth_configured"] is True
    assert "topsecret" not in json.dumps(body)
