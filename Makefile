.PHONY: up down logs backend-install backend-run worker migrate test test-integration lint frontend-run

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
frontend-run:
	cd frontend && npm run dev
