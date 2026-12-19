# Phase 1: Project Setup

## Purpose

Build the foundation that every later phase plugs into:

- The full folder structure, so each module has a known home.
- Local infrastructure: PostgreSQL 17 with the **pgvector** extension, and **Redis 7**, both in Docker.
- A FastAPI backend with typed settings loaded from environment variables, and two health endpoints.
- A Next.js frontend that calls the backend and shows whether each service is healthy.
- Tests, a linter, and a GitHub Actions CI pipeline.

At the end of this phase you can prove that the browser, the API, the database, and Redis all talk to each other.

## Architecture in this phase

```
Browser (localhost:3000) ──fetch──► FastAPI (localhost:8000) ──► PostgreSQL+pgvector (5432)
                                                             └─► Redis (6379)
```

## Prerequisites

| Tool | Version | Check with |
|---|---|---|
| Git | any recent | `git --version` |
| Python | 3.12 (3.13 also works) | `python3.12 --version` |
| Node.js | 22 LTS | `node --version` |
| Docker Desktop / Docker Engine | 24+ with Compose v2 | `docker compose version` |

Windows users: use WSL2 (Ubuntu) and run every command inside it.

## Library versions used (checked against PyPI and npm on 2026-12-19)

Backend: fastapi 0.168, uvicorn 0.58, pydantic 2.14, pydantic-settings 2.16, psycopg 3.3, redis-py 8.2, pytest 9.2, httpx2 2.18 (the HTTP client Starlette's TestClient now uses), ruff 0.17.
Frontend: next 16.5, react 19.3, tailwindcss 4.3, TypeScript 5, ESLint 10.
Infrastructure: `pgvector/pgvector:0.8.1-pg17`, `redis:7.4-alpine`.

Versions are pinned to a minor range in `backend/pyproject.toml` (for example `>=0.168,<0.169`), so you get bug fixes but no surprise breaking changes.

## Folder structure created

```
devguard-ai/
├── .github/workflows/ci.yml      # CI: lint + unit + integration tests, frontend build
├── .env.example                  # template for secrets; copy to .env
├── .gitignore
├── Makefile                      # shortcuts: make up, make test, ...
├── docker-compose.yml            # Postgres+pgvector and Redis
├── README.md
├── docs/
│   ├── architecture.md           # overview, architecture, roadmap
│   └── phase-1-setup.md          # this file
├── infrastructure/postgres/init.sql   # enables vector + pgcrypto extensions
├── backend/
│   ├── pyproject.toml            # dependencies + pytest + ruff config
│   ├── app/
│   │   ├── main.py               # FastAPI app factory
│   │   ├── api/health.py         # /health/live and /health/ready
│   │   ├── core/config.py        # Settings from env vars
│   │   ├── core/logging.py
│   │   └── agents/ workflows/ scanners/ rag/ database/ workers/
│   │       integrations/ models/ schemas/ services/   (empty packages for later phases)
│   └── tests/
│       ├── conftest.py           # TestClient fixture
│       └── test_health.py
└── frontend/                     # created by create-next-app
    ├── app/layout.tsx, app/page.tsx
    ├── components/system-status.tsx
    └── services/api.ts           # typed API client
```

## Step-by-step

### 1. Unpack and initialise Git

```bash
unzip devguard-ai-phase1.zip && cd devguard-ai
git init -b main
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into SECRET_KEY in .env
```

### 2. Start PostgreSQL and Redis

```bash
docker compose up -d
docker compose ps
```

Expected: both containers show `Up ... (healthy)` within about 15 seconds.

Check pgvector yourself:

```bash
docker compose exec postgres psql -U devguard -d devguard -c "SELECT extname, extversion FROM pg_extension;"
```

Expected rows: `plpgsql`, `vector 0.8.1`, `pgcrypto`.

### 3. Backend

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate          # Windows (WSL) same command
pip install --upgrade pip
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest                             # unit tests, no Docker needed
pytest -m integration              # talks to the real containers
uvicorn app.main:app --reload --port 8000
```

Expected test output:

```
6 passed, 1 deselected
1 passed, 6 deselected        # integration run
```

In another terminal:

```bash
curl http://localhost:8000/health/live
# {"status":"ok"}
curl http://localhost:8000/health/ready
# {"status":"ok","checks":{"postgres":{"status":"ok","pgvector":"0.8.1"},"redis":{"status":"ok"}}}
```

Open http://localhost:8000/docs to see the auto-generated Swagger UI.

**Failure test:** run `docker compose stop redis`, then curl `/health/ready` again. You should get HTTP **503** with `"redis":{"status":"error","detail":"ConnectionError"}`. Bring Redis back with `docker compose start redis`.

### 4. Frontend

The frontend is already included in the zip (it was generated with the command below). Only run that command if you start from scratch:

```bash
npx create-next-app@16 frontend --ts --tailwind --eslint --app --no-src-dir \
  --import-alias "@/*" --use-npm --turbopack --yes
```

Run it:

```bash
cd frontend
npm install
echo 'NEXT_PUBLIC_API_URL=http://localhost:8000' > .env.local
npm run lint
npm run dev
```

Open http://localhost:3000. Expected: a "System status" card with API, PostgreSQL, pgvector 0.8.1, and Redis all marked **healthy**. If you stop the backend and reload, you will see a red "Backend unreachable" box, which is the error state.

### 5. Commit

```bash
cd ..        # repo root
git add .
git status   # make sure .env and .venv are NOT listed
git commit -m "chore: phase 1 project setup (FastAPI, Next.js, Postgres+pgvector, Redis, CI)"
```

Optional: create an empty GitHub repo and push. CI will then run on every push.

```bash
git remote add origin git@github.com:<you>/devguard-ai.git
git push -u origin main
```

## How the code works (in simple terms)

**`core/config.py`: settings.** `Settings` extends Pydantic's `BaseSettings`. Each field (for example `database_url`) is read automatically from the matching environment variable (`DATABASE_URL`) or from `.env`. Pydantic validates types: `environment` must be one of three words, or the app refuses to start. Secrets use `SecretStr`, so printing or logging the settings shows `**********` instead of the key. `@lru_cache` on `get_settings()` means the `.env` file is read once and then reused, which is a simple singleton.

**`main.py`: app factory.** `create_app()` builds and returns the FastAPI app instead of creating it at import time. Tests call `create_app()` to get a fresh app each time. CORS middleware lets only the dashboard's origin (`http://localhost:3000`) call the API from a browser. Any other website is blocked by the browser.

**`api/health.py`: liveness vs readiness.** This is a common interview question.
- *Liveness* (`/health/live`) asks whether the process is alive. If it fails, restart the container.
- *Readiness* (`/health/ready`) asks whether the app can do useful work, meaning its dependencies are reachable. If it fails, stop sending traffic but don't restart.
`ready` runs `SELECT 1` on Postgres, checks that the `vector` extension exists, and sends `PING` to Redis. Each check catches its own exceptions and returns only the exception's *type name*, so connection strings or passwords never leak in a response. If anything is down, the endpoint returns 503.
`Depends(get_settings)` is FastAPI dependency injection: FastAPI calls `get_settings()` and passes the result in. Tests can override it.

**`tests/test_health.py`.** Unit tests use `monkeypatch` to replace the real checks with fakes, so they run in milliseconds without Docker. That is isolation. One test is marked `@pytest.mark.integration` and hits the real containers. By default `pytest` skips it (`-m 'not integration'` in `pyproject.toml`), and `pytest -m integration` runs only that test.

**`docker-compose.yml`.** Ports are bound to `127.0.0.1`, so the database is not reachable from your network. Named volumes keep data across restarts. `init.sql` runs only the first time the volume is created. If you change it later, run `docker compose down -v` to reset (this deletes local data). Health checks let other services wait for "healthy" rather than just "started".

**`frontend/services/api.ts`.** Holds a single `request()` helper, so every call has the same base URL, headers, and error handling. `NEXT_PUBLIC_` env vars are compiled into browser code, so **never put secrets in a `NEXT_PUBLIC_` variable**.

**`frontend/components/system-status.tsx`.** A client component (`"use client"`) with a small state machine: `loading → ready | error`. Phase 8 uses this pattern of loading, error, and empty states on every page.

**`.github/workflows/ci.yml`.** On each push or PR it starts Postgres and Redis as service containers, installs the backend, lints it, runs unit and integration tests, and builds the frontend. `permissions: contents: read` gives the CI token the least privilege it needs.

## Testing checklist (send me these results)

1. Output of `docker compose ps`
2. Output of `pytest` and `pytest -m integration`
3. Output of `curl http://localhost:8000/health/ready`
4. A screenshot (or description) of http://localhost:3000
5. Any errors you hit, pasted in full

## Troubleshooting

| Symptom | Fix |
|---|---|
| `port 5432 is already allocated` | A local Postgres is running. Stop it, or change the left side of the port mapping to `"127.0.0.1:5433:5432"` and update `DATABASE_URL`. |
| `pgvector: "missing"` | The volume was created before `init.sql` was mounted. Run `docker compose down -v && docker compose up -d`. |
| `python3.12: command not found` | Install it (`brew install python@3.12`, `sudo apt install python3.12-venv`, or use `uv python install 3.12`). |
| Browser shows "Backend unreachable" while curl works | Check `CORS_ORIGINS` in `.env` includes `http://localhost:3000`, then restart uvicorn. |

## What is simulated or not yet implemented

Nothing in Phase 1 is simulated. The following come in later phases: database tables and migrations (2), GitHub, webhooks and Celery (3), scanners (4), agents and Gemini (5–6), RAG and MCP (7), the real dashboard and authentication (8), and production Docker images and AWS (10). `GEMINI_API_KEY`, `GITHUB_APP_ID`, and `GITHUB_WEBHOOK_SECRET` are read by the settings now but not used yet.
