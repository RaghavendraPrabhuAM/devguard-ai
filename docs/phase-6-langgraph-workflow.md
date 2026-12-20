# Phase 6: LangGraph Review Workflow

## Purpose

Phases 3 to 5 built the pieces: fetching the PR, scanning it, and six agents. Phase 6 joins them into one **durable, observable workflow**:

- every step is a node in a LangGraph `StateGraph`, with a typed state;
- the four finder agents and the test agent run **in parallel**;
- after every node the state is **checkpointed in PostgreSQL**, so a crashed worker resumes where it stopped instead of paying for the LLM calls again;
- the dashboard can show the **current step** of a running review;
- findings reach GitHub **only after a human approves them** (`POST /reviews/{id}/publish`).

## Library versions (2026-12-20)

langgraph 1.3.5, langgraph-checkpoint-postgres 3.3.0 (uses psycopg 3 and psycopg-pool).

## The graph

```
START → receive_pr → fetch_context → parse_code → run_scanners
          run_scanners ──(no reviewable files)──────────────────────→ generate_report
          run_scanners → retrieve_guidance
              ├→ bug_agent ─────────┐
              ├→ security_agent ────┤
              ├→ quality_agent ─────┤   (one superstep: all five run in parallel)
              ├→ performance_agent ─┤
              └→ test_agent ────────┘
                                    → aggregate → verify → generate_report → store_results → END
```

| Node | Does | Retries |
|---|---|---|
| `receive_pr` | loads the run and PR from the database | |
| `fetch_context` | GitHub: PR metadata, changed files, full file contents | 3 attempts on network/5xx errors |
| `parse_code` | Tree-sitter structure and duplicate detection | |
| `run_scanners` | Semgrep and Bandit in the sandbox | |
| `retrieve_guidance` | RAG lookup of OWASP/CWE and team rules (no-op until Phase 7) | failure is logged, never fatal |
| `*_agent` | one agent each; results merged with a list reducer | each agent retries Gemini internally |
| `aggregate` | collects candidate findings from all agents | |
| `verify` | Verification agent: lines, duplicates, evidence, severity, confidence | |
| `generate_report` | Markdown report | |
| `store_results` | replaces this run's findings, tests and agent executions; writes the summary | 3 attempts |

Publishing is deliberately **not** a node.

## What was added

```
backend/app/workflows/
├── state.py         # ReviewState TypedDict (JSON-only, so it can be checkpointed)
├── review_graph.py  # WorkflowDeps + build_review_graph(deps, checkpointer)
├── report.py        # severity counts and the Markdown report
└── store.py         # idempotent persistence of a finished state
backend/app/services/review_runner.py   # now runs the graph with a Postgres checkpointer
backend/app/services/publish.py         # approved findings -> one GitHub review
backend/app/rag/retriever.py            # guidance hook (filled in by Phase 7)
backend/tests/test_workflow.py          # node order, parallel agents, crash-resume, publish
```

## Checkpoints and resuming

`thread_id` is the review run id. `PostgresSaver.setup()` creates LangGraph's own tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) the first time a worker runs. Alembic is told to ignore them (`include_object` in `migrations/env.py`), so `alembic check` stays clean.

When a task is delivered again (Celery `acks_late`) and the run is still `running`, the runner sees a saved checkpoint with pending nodes and calls `graph.invoke(None, config)`, which continues from the last completed node. `test_crashed_worker_resumes_from_checkpoint` kills the run inside `verify` and checks that the resumed run starts at `verify`, does not re-run any agent and makes no new GitHub requests.

A run that fails with an ordinary exception is marked `failed` with the error; it is never left `running`.

## Publishing approved findings

```
PATCH /api/v1/findings/{id}            {"status": "approved"}     (or "dismissed")
POST  /api/v1/reviews/{id}/publish     {"finding_ids": ["..."]}
```

- Only `approved` findings can be published; anything else gives 409.
- The repository must be connected through the GitHub App installation (public repos reviewed via a plain token are read-only): 409 otherwise.
- If the PR has new commits since the review, publishing is refused (line numbers might be wrong); run a new review.
- One GitHub review with `event: COMMENT` is created. DevGuard never approves or requests changes.
- Findings on lines in the diff become inline comments (multi-line ranges supported); others go into the review body.
- `@` in model-written text is neutralised (`@` + zero-width space), so a finding can't ping people or teams.
- Each publish is recorded in the audit log with the user, PR, findings and GitHub review id.

## Tests never call Gemini

`tests/conftest.py` has an autouse fixture that disables the real LLM, even when `GEMINI_API_KEY` is set in `.env`. Before this fixture existed, the integration tests used the real key, hit the free-tier daily limit and looked like they hung while waiting on retries.

## How to run

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q                  # unit
.\.venv\Scripts\python.exe -m pytest -q -m integration   # needs docker compose up
.\.venv\Scripts\celery.exe -A app.workers.celery_app worker -l info --pool=solo
```

## Gemini free-tier limits

On the free tier, `gemini-3.7-flash` allows about 20 requests a day. One review uses 6 requests (5 agents and the verifier), so that is about 3 reviews a day. `gemini-3.5-flash-lite` is cheaper and, on this key, still had free quota when the flash model had run out; set `GEMINI_MODEL=gemini-3.5-flash-lite` in `.env` while developing, or enable billing for the stronger model.
