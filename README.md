# DevGuard AI

Multi-agent autonomous code review and application security platform. DevGuard reviews GitHub Pull Requests with six specialised AI agents (bug, security, quality, performance, tests, and verification), orchestrated by LangGraph. It backs each finding with Semgrep, Bandit, and Tree-sitter evidence and shows the results in a Next.js dashboard.

> **Status:** Phase 9 of 10 (testing and security) complete. See [docs/architecture.md](docs/architecture.md) for the full design and roadmap.

## Quick start (local)

```bash
cp .env.example .env                 # then set SECRET_KEY
docker compose up -d                 # PostgreSQL + pgvector, Redis
docker build -t devguard-scanner:1 infrastructure/scanner   # scanner sandbox (optional)

cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
pytest && pytest -m integration
uvicorn app.main:app --reload --port 8000

# new terminal: background worker (add --pool=solo on native Windows)
cd backend && celery -A app.workers.celery_app worker -l info

# new terminal
cd frontend && npm install && npm run dev   # http://localhost:3000
```

## Repository layout

| Path | Contents |
|---|---|
| `backend/app/api` | FastAPI routers |
| `backend/app/core` | Settings, logging, security helpers |
| `backend/app/models`, `schemas`, `database` | SQLAlchemy models, Pydantic schemas, DB session (Phase 2) |
| `backend/app/integrations` | GitHub API client (Phase 3) |
| `backend/app/scanners` | Tree-sitter, Semgrep, Bandit (Phase 4) |
| `backend/app/agents` | The six review agents (Phase 5) |
| `backend/app/workflows` | LangGraph review graph (Phase 6) |
| `backend/app/rag` | Embeddings and pgvector retrieval (Phase 7) |
| `backend/app/workers` | Celery tasks (Phase 3) |
| `frontend/` | Next.js dashboard |
| `infrastructure/` | Database init, Nginx, deployment (Phase 10) |
| `docs/` | Architecture and per-phase guides |

## Progress

- [x] Phase 1: Project setup ([guide](docs/phase-1-setup.md))
- [x] Phase 2: FastAPI and database ([guide](docs/phase-2-database-auth.md))
- [x] Phase 3: GitHub integration ([guide](docs/phase-3-github-integration.md))
- [x] Phase 4: Static scanners ([guide](docs/phase-4-static-scanners.md))
- [x] Phase 5: AI agents ([guide](docs/phase-5-ai-agents.md))
- [x] Phase 6: LangGraph orchestration ([guide](docs/phase-6-langgraph-workflow.md))
- [x] Phase 7: RAG and MCP ([guide](docs/phase-7-rag-mcp.md))
- [x] Phase 8: Frontend dashboard ([guide](docs/phase-8-dashboard.md))
- [x] Phase 9: Integration testing and security ([guide](docs/phase-9-testing-security.md), [security model](docs/security.md))
- [ ] Phase 10: Docker and AWS deployment

## Security

Secrets live only in `.env` (git-ignored). PR code is treated as untrusted data and never executed. Nothing is posted to GitHub without explicit user approval.
