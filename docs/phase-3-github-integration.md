# Phase 3: GitHub Integration

## Purpose

Connect DevGuard to GitHub so that opening or updating a Pull Request starts a review automatically:

- A **GitHub App** that reads PR code and later posts review comments, with least privilege.
- **GitHub OAuth sign-in**, issuing the same DevGuard JWT as Phase 2.
- **Signed webhooks**: HMAC-SHA256 verification, duplicate-delivery protection, and a fast `202 Accepted`.
- A **Celery worker** (Redis broker) that fetches the PR's changed files and diff in the background.
- A **manual "review this PR" endpoint**, so you can test with any public repository before the App is set up.

## Library versions (PyPI, 2026-12-19)

celery[redis] 5.7, PyJWT[crypto] 2.15 (RS256 for the App JWT), httpx2 2.18 for GitHub API calls.

## Architecture

```
GitHub ──POST /api/v1/webhooks/github (X-Hub-Signature-256)──► FastAPI
   1. size check  2. HMAC verify  3. dedupe X-GitHub-Delivery  4. upsert repo/PR
   5. create review_run(queued)  6. COMMIT  7. enqueue task  8. return 202 (< 100 ms)
                                                   │ Redis
                                                   ▼
                              Celery worker: review_pull_request(run_id)
                              ├─ installation token (App JWT → /access_tokens, cached 55 min)
                              ├─ GET /pulls/{n}, /pulls/{n}/files (paginated), /contents/{path}?ref=head
                              ├─ parse diffs → added + commentable line numbers per file
                              └─ status running → completed | failed (never stuck in "running")
```

## What was added

```
backend/app/
├── integrations/github/
│   ├── auth.py        # App JWT (RS256, 9 min) + installation-token cache
│   ├── client.py      # REST client: retries/backoff, pagination, PR, files, contents, reviews, OAuth
│   ├── diff.py        # unified-diff parser → added/context lines, hunks
│   └── signature.py   # HMAC-SHA256 verify with hmac.compare_digest
├── services/
│   ├── webhooks.py        # installation, installation_repositories, pull_request handlers
│   ├── pr_context.py      # downloads changed files as text, skip rules, language detection
│   ├── github_access.py   # chooses installation token vs public access
│   └── review_runner.py   # the worker's job (scanners/agents plug in from Phase 4)
├── workers/celery_app.py, tasks.py
└── api/v1/webhooks.py, github.py   # webhook, OAuth login/callback, status, manual review
migrations/versions/..._installation_installed_by.py
```

## New endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/webhooks/github` | GitHub webhook receiver (signature required) |
| GET | `/api/v1/github/status` | Which GitHub settings are configured (never the values) |
| GET | `/api/v1/auth/github/login` | Redirects to GitHub sign-in |
| GET | `/api/v1/auth/github/callback` | GitHub redirects back here; redirects to the dashboard with a JWT |
| POST | `/api/v1/repositories/{id}/pulls/{number}/reviews` | Start a review by hand |

## Run it

```bash
docker compose up -d
cd backend && pip install -e ".[dev]" && alembic upgrade head
pytest                    # 32 unit tests
pytest -m integration     # 25 tests (webhooks → DB → worker, OAuth, manual review)
uvicorn app.main:app --reload --port 8000
# second terminal:
celery -A app.workers.celery_app worker -l info              # Linux/macOS/WSL
celery -A app.workers.celery_app worker -l info --pool=solo  # native Windows
```

**Try it without any GitHub setup (public repos only).** Register in `/docs`, add the repository `octocat/Hello-World`, then call `POST /repositories/{id}/pulls/1/reviews`. About two seconds later, `GET /reviews` shows the run as `completed`, with the fetched files in `summary`. Anonymous GitHub access is limited to 60 requests an hour. Set `GITHUB_TOKEN` (a fine-grained token with **no** permissions, read-only access to public repos) to raise that to 5,000.

## Setting up the real GitHub App (about 10 minutes)

GitHub has to reach your machine for webhooks. Locally, use a tunnel such as [smee.io](https://smee.io) (free, made for GitHub webhooks):

```bash
npx smee-client --url https://smee.io/<your-channel> --target http://127.0.0.1:8000/api/v1/webhooks/github
```

1. Go to GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**.
2. **Name:** e.g. `devguard-<you>`. **Homepage URL:** `http://localhost:3000`.
3. **Callback URL:** `http://localhost:8000/api/v1/auth/github/callback`. Tick **Request user authorization (OAuth) during installation**.
4. **Webhook URL:** your smee URL. **Webhook secret:** generate one with `python -c "import secrets; print(secrets.token_hex(32))"`.
5. **Repository permissions:** *Contents: Read-only*, *Metadata: Read-only*, *Pull requests: Read and write*. Leave everything else at *No access*.
6. **Subscribe to events:** *Pull request*. (Installation events are always sent.)
7. **Where can this app be installed:** *Only on this account*.
8. Create the App. On its page: note the **App ID** and **Client ID**, then **Generate a new client secret**, then **Generate a private key** (downloads a `.pem`).
9. Fill in `.env` (never commit it):

```bash
GITHUB_APP_ID=123456
GITHUB_APP_SLUG=devguard-you
GITHUB_APP_PRIVATE_KEY_PATH=C:/keys/devguard-you.private-key.pem   # keep it outside the repo
GITHUB_WEBHOOK_SECRET=<the secret from step 4>
GITHUB_CLIENT_ID=Iv23...
GITHUB_CLIENT_SECRET=<client secret>
```

10. Restart uvicorn and the worker. `GET /api/v1/github/status` should now show everything `true`.
11. Install the App on a test repository (`https://github.com/apps/<slug>/installations/new`), then sign in at `http://localhost:8000/api/v1/auth/github/login`. Open a PR in that repo, and the worker log shows the review.

## How the code works (in simple terms)

**Why a GitHub App and not a personal token?** An App is installed on chosen repositories only. It gets exactly three permissions, and it authenticates with tokens that expire after an hour. A leaked installation token is useless the next hour. A leaked personal token can do anything you can.

**App authentication, step by step.** The App signs a 9-minute JWT with its RSA private key (RS256). It sends that JWT to `POST /app/installations/{id}/access_tokens`, and GitHub replies with an installation token. That token is cached in memory until 5 minutes before it expires. Nothing is stored in the database except the `installation_id`.

**Webhook security.** GitHub signs the raw request body with your webhook secret. We recompute the HMAC over the exact bytes we received, before parsing any JSON, and compare the two with `hmac.compare_digest`, which takes the same time wherever the strings differ (no timing leak). If no secret is configured, the endpoint refuses everything with 503. It never runs "unsigned mode".

**Idempotency.** GitHub can deliver the same event twice. `review_runs.delivery_id` is UNIQUE and is checked first, so a duplicate never starts a second review. When a new push arrives (`synchronize`), older queued runs for that PR are marked `cancelled`. The worker also ignores runs that aren't `queued`, so a redelivered Celery message is harmless.

**Commit before enqueue.** The run row is committed before the task is sent. Otherwise a fast worker could look for a run that doesn't exist yet.

**Retries.** The GitHub client retries 429, 5xx and secondary-rate-limit 403s with exponential backoff and jitter (1, 2, 4, 8 seconds), and honours `Retry-After`. It never retries a 404 or a 401.

**Untrusted code.** Changed files are downloaded as text and kept in memory. They are never written anywhere executable, imported or run. Lock files, minified, vendored, binary and over-200 KB files are skipped, with the reason recorded in the run's `summary`.

**OAuth sign-in.** `/auth/github/login` sends you to GitHub with a signed, 10-minute `state` token. A matching nonce is stored in an HttpOnly cookie, which stops login-CSRF. The callback swaps the `code` for a user token, reads your profile, then throws that token away. It links any installations you made and redirects to the dashboard with a DevGuard JWT in the URL **fragment** (`#token=`), which browsers never send to servers.

**Celery settings.** The worker uses JSON serialisation only (pickle would let a poisoned queue message run code). `acks_late` means a crashed worker's task is redelivered. `prefetch=1` stops one worker hoarding long reviews. Hard time limits are 9 and 10 minutes. On native Windows, start it with `--pool=solo`.

## Testing checklist

1. `pytest`: 32 passed. `pytest -m integration`: 25 passed.
2. Manual review of `octocat/Hello-World#1` reaches `completed` with the Celery worker running.
3. (After the App setup) opening a PR in your test repo creates a run within a second.

## Simulated or not yet implemented

- **Simulated until you create the GitHub App:** the tests use a fake GitHub API (`tests/github_fakes.py`) and locally signed webhooks. Manual reviews of public repositories use the real GitHub API anonymously.
- **Not yet:** the worker only fetches context. Scanners (Phase 4), agents (Phase 5) and the workflow (Phase 6) add the analysis. Posting comments back (`create_review`) is wired in the client and is used by the approval flow later.
