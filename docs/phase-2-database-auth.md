# Phase 2: FastAPI and Database

## Purpose

Give DevGuard a real data layer and a way to know who is calling the API:

- SQLAlchemy 2 models for every table in the architecture's data model.
- Alembic migrations, so the schema is versioned and reproducible.
- Service functions (CRUD) that always scope data to the signed-in user.
- JWT authentication: register, log in, and call protected endpoints with a Bearer token.
- An audit log that records security-relevant actions from day one.

## Library versions (checked against PyPI on 2026-12-19)

sqlalchemy 2.1, alembic 1.20, pgvector (Python) 0.5, PyJWT 2.15, pwdlib 0.4 (Argon2id), email-validator 2.4.

## What was added

```
backend/
├── alembic.ini
├── migrations/
│   ├── env.py                          # reads DATABASE_URL from app settings
│   └── versions/20261219_..._initial_schema.py
└── app/
    ├── core/security.py                # Argon2 password hashing, JWT create/decode
    ├── database/base.py, session.py    # Base, UUID + timestamp mixins, engine, get_db
    ├── models/                         # users, installations, repositories, PRs, review runs,
    │                                   # agent executions, findings, test suggestions,
    │                                   # audit logs, RAG documents + chunks (vector(768))
    ├── schemas/__init__.py             # Pydantic request/response models
    ├── services/                       # users, repositories, reviews, audit
    └── api/
        ├── deps.py                     # get_db, get_current_user
        └── v1/auth.py, repositories.py, reviews.py
```

## Data model

```
users 1─* github_installations 1─* repositories 1─* pull_requests 1─* review_runs
review_runs 1─* agent_executions | findings | test_suggestions
audit_logs (actor, action, target, metadata)
rag_documents 1─* rag_chunks (embedding vector(768), HNSW cosine index)
```

Design notes:
- **UUID primary keys** (`gen_random_uuid()`), so ids can't be guessed by counting.
- **Enums stored as VARCHAR + CHECK** (`native_enum=False`). Adding a value later is a normal migration rather than `ALTER TYPE`.
- **Cascades:** deleting a repository deletes its PRs, runs, findings and suggestions. Deleting a user keeps the audit log but sets `actor_user_id` to NULL.
- **`github_comment_id` is BIGINT**, because GitHub ids no longer fit in 32 bits.
- **The migration creates the `vector` and `pgcrypto` extensions itself**, so it also works on databases where `init.sql` never ran (CI, AWS RDS).

## API endpoints (all under `/api/v1`)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | no | Create a local account (password ≥ 12 chars), returns a JWT |
| POST | `/auth/login` | no | Returns a JWT |
| GET | `/auth/me` | yes | Current user |
| GET/POST | `/repositories` | yes | List or add repositories |
| GET/PATCH | `/repositories/{id}` | yes | Read, or toggle `is_active` / `auto_review` |
| GET | `/repositories/{id}/pulls` | yes | Pull requests seen for the repo |
| GET | `/reviews?pull_request_id=` | yes | Paginated review runs |
| GET | `/reviews/{id}` | yes | Run with findings, agent executions, test suggestions |
| PATCH | `/findings/{id}` | yes | Set status to `open`, `approved` or `dismissed` |
| GET | `/audit-logs` | yes | Your own audit trail |

Open http://localhost:8000/docs, click **Authorize**, and paste the `access_token` to try them.

## Run it

```bash
docker compose up -d
cd backend
pip install -e ".[dev]"
alembic upgrade head          # create the tables in the dev database
alembic check                 # "No new upgrade operations detected" = models match migrations
pytest                        # 16 unit tests, no Docker needed
pytest -m integration         # 11 tests against a separate devguard_test database
uvicorn app.main:app --reload --port 8000
```

Windows (native, not WSL): use `.venv\Scripts\alembic.exe`, `.venv\Scripts\pytest.exe` and so on, or activate the venv with `.venv\Scripts\Activate.ps1`.

Try it with curl:

```bash
curl -X POST localhost:8000/api/v1/auth/register -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"a-long-password-123"}'
# {"access_token":"eyJ...","token_type":"bearer","expires_in":3600}
curl localhost:8000/api/v1/auth/me -H "Authorization: Bearer eyJ..."
```

## How the code works (in simple terms)

**Sessions and transactions.** `get_db()` opens one SQLAlchemy session per request and always closes it. Endpoints call `db.commit()` once at the end, so a request either fully succeeds or changes nothing.

**Authentication.** Passwords are hashed with **Argon2id**, the algorithm OWASP currently recommends. Login returns a short-lived **JWT** signed with `SECRET_KEY` (HS256, 60 minutes). It carries only the user id, the token type, and its issue and expiry times. `get_current_user` checks the signature, the expiry and the token type. It passes an explicit `algorithms=["HS256"]` list, which blocks the classic `alg: none` forgery. In production, the app refuses to start if `SECRET_KEY` is still the default or shorter than 32 characters.

**No account enumeration.** A wrong password and an unknown email return the same 401 message, and login does the same Argon2 work in both cases. Both failures are written to the audit log.

**Authorization (who may see what).** Every service function filters by `owner_user_id`. Asking for another user's repository returns **404, not 403**, so an attacker can't learn which ids exist.

**Schemas vs models.** API responses are Pydantic schemas built `from_attributes`. A column like `hashed_password` can never appear in a response, because it isn't in the schema.

**Tests.** `conftest.py` creates a `devguard_test` database. It runs `alembic downgrade base` and then `upgrade head`, which tests both directions of the migration. Each test then runs inside a transaction that is rolled back afterwards. The app's own `commit()` calls only release a SAVEPOINT (`join_transaction_mode="create_savepoint"`), so tests stay isolated and fast.

## Testing checklist

1. `alembic upgrade head` and `alembic check` output
2. `pytest`: 16 passed. `pytest -m integration`: 11 passed
3. A register → me curl round trip

## Simulated or not yet implemented

Nothing in this phase is simulated. Email/password accounts exist for local development. GitHub OAuth sign-in (Phase 3) issues the same JWTs and links accounts by GitHub id or email.
