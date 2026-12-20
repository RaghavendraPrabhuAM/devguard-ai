.PHONY: up down logs backend-install backend-run worker migrate test test-integration lint frontend-run prod-build prod-up prod-down prod-logs

up:                ## start PostgreSQL + Redis
	docker compose up -d
down:
	docker compose down
logs:
	docker compose logs -f
backend-install:
	cd backend && python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
migrate:            ## apply database migrations
	cd backend && .venv/bin/alembic upgrade head
rag-ingest:         ## embed the guideline documents into pgvector
	cd backend && .venv/bin/python -m app.rag.ingest
mcp:                ## run the read-only MCP server over stdio (needs MCP_USER_EMAIL)
	cd backend && .venv/bin/python -m app.mcp_server
backend-run:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000
test:
	cd backend && .venv/bin/pytest
test-integration:
	cd backend && .venv/bin/pytest -m integration
lint:
	cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .
worker:             ## start the Celery worker
	cd backend && .venv/bin/celery -A app.workers.celery_app worker -l info
demo:               ## create a demo repository and review it (EMAIL=you@example.com)
	cd backend && .venv/bin/python -m app.demo --email $(EMAIL)
frontend-run:
	cd frontend && npm run dev

# --- Production (Phase 10): see docs/phase-10-deployment.md ---
PROD = docker compose -f docker-compose.prod.yml --env-file .env.production
prod-build:
	$(PROD) build
prod-up:
	$(PROD) up -d
prod-down:
	$(PROD) down
prod-logs:
	$(PROD) logs -f api worker
