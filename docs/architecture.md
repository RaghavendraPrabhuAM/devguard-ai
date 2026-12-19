# DevGuard AI: Project Overview and Architecture

DevGuard AI is a multi-agent code review and application security platform. You connect it to a GitHub repository. Each time someone opens or updates a Pull Request, DevGuard reviews the changed code and writes a report. The report covers bugs, security vulnerabilities, code quality, performance, and suggested tests. Every finding carries evidence: the exact lines, a scanner result when one exists, and a reference to the guidance used. A human then decides which findings get posted back to GitHub as review comments.

---

## 1. Why this exists (real-world use cases)

| Who | Problem today | What DevGuard does |
|---|---|---|
| Small teams without a security engineer | PRs get merged with SQL injection or hardcoded keys because nobody is looking for them | Runs Semgrep and Bandit on every PR, then uses an LLM to explain each hit in context and filter out noise |
| Busy senior reviewers | They spend review time on null checks and naming instead of design | Handles the mechanical findings first, so humans can focus on architecture |
| Open-source maintainers | External contributors send untrusted code | Reviews it statically and never executes it |
| Teams with compliance needs (SOC 2, ISO 27001) | Need proof that code was reviewed for security | Stores every review run, finding, and approval in an audit log |
| Students and juniors | Don't know why something is insecure | Each finding explains the risk and links to secure-coding guidance |

Commercial tools in this space include GitHub Advanced Security (CodeQL), Snyk Code, SonarQube, CodeRabbit, and Amazon CodeGuru. DevGuard combines the deterministic scanners those tools use with LLM reasoning and a verification step.

---

## 2. Design principles

1. **Evidence over opinion.** An LLM claim with no line reference, no scanner hit, and no reasoning that can be checked is downgraded or dropped by the Verification Agent.
2. **PR code is untrusted data.** It is parsed and scanned, and it is never executed. It is passed to the LLM inside clearly marked data blocks, and any instructions it contains are ignored (prompt-injection defence).
3. **Humans approve every write.** DevGuard reads from GitHub automatically, but it posts comments only after a user approves them in the dashboard.
4. **Least privilege.** The GitHub App asks only for `pull_requests: write`, `contents: read`, and `metadata: read`. Each agent may call only the tools it needs.
5. **Agents have distinct jobs.** Each agent has its own prompt, its own inputs (for example, Security gets Semgrep and Bandit output, Performance gets loop and query patterns from Tree-sitter), and its own output schema. They are not one prompt copied six times.

---

## 3. High-level architecture

```
                ┌─────────────────────────────┐
  Developer ───►│  Next.js Dashboard (3000)   │
                └──────────────┬──────────────┘
                               │ REST (JWT)
 GitHub ──webhook (HMAC)──►┌───▼──────────────────────────┐
                           │  FastAPI backend (8000)       │
                           │  auth · repos · PRs · reviews │
                           └───┬───────────────┬──────────┘
                               │ enqueue        │ SQLAlchemy
                         ┌─────▼─────┐   ┌──────▼──────────────┐
                         │  Redis    │   │ PostgreSQL+pgvector │
                         │  broker   │   │ app data+embeddings │
                         └─────┬─────┘   └──────▲──────────────┘
                               │                 │
                     ┌─────────▼─────────────────┴─────────┐
                     │ Celery worker                        │
                     │  └─ LangGraph review workflow        │
                     │       ├─ GitHub client (REST API)    │
                     │       ├─ Tree-sitter parser          │
                     │       ├─ Semgrep / Bandit (sandboxed)│
                     │       ├─ 6 agents ──► Gemini API     │
                     │       ├─ RAG retriever (pgvector)    │
                     │       └─ MCP tool server             │
                     └──────────────────────────────────────┘
```

Why a worker? A full review takes 30 to 120 seconds. GitHub expects a webhook response within 10 seconds. So FastAPI validates the webhook, saves a `review_run` row, pushes a job to Redis, and returns `202 Accepted` right away. The Celery worker does the slow work.

---

## 4. End-to-end workflow

1. **Connect.** The user signs in with GitHub OAuth and installs the DevGuard GitHub App on chosen repositories. We store the `installation_id`, not a personal token.
2. **PR opened.** GitHub sends `pull_request` (`opened` or `synchronize`) to `POST /api/v1/webhooks/github`.
3. **Validate.** The backend computes `HMAC-SHA256(body, webhook_secret)` and compares it with the `X-Hub-Signature-256` header using a constant-time compare. It also deduplicates on `X-GitHub-Delivery`.
4. **Queue.** It creates a `review_run` with status `queued` and sends a Celery task.
5. **LangGraph workflow** (in the worker):

```
receive_pr → fetch_context → parse_code → run_scanners
          → ┌ bug_agent ┐
            ├ security_agent ┤
            ├ quality_agent ┤  (parallel fan-out)
            ├ performance_agent ┤
            └ test_agent ┘
          → aggregate → verify → generate_report → store_results
          → (conditional) publish_to_github ← only after user approval
```

   - Typed shared state (`ReviewState`, a Pydantic or TypedDict model) flows through every node.
   - Conditional routing: if there are no supported files, skip straight to the report. If scanners fail, agents still run but report that scanner evidence is missing.
   - Retries: Gemini and GitHub calls use exponential backoff. An agent that keeps failing is marked `failed` and the run continues.
   - Checkpoints: the PostgreSQL checkpointer saves state after each node, so a crashed worker can resume.
6. **Store.** Findings, agent executions (tokens, latency, status), and test suggestions are written to PostgreSQL.
7. **Review in the dashboard.** The user sees severity counts, code snippets, suggested fixes, and test suggestions.
8. **Publish (optional).** The user selects findings and clicks Publish. The backend posts one PR review with inline comments and writes an audit log entry.

---

## 5. The six agents

| Agent | Inputs it gets | Looks for | Output |
|---|---|---|---|
| Bug Detection | Diff hunks, Tree-sitter function bodies | Wrong conditions, off-by-one, null/None handling, unhandled exceptions | `Finding[]` with category `bug` |
| Security | Diff, Semgrep and Bandit results, RAG secure-coding guidance (OWASP, CWE) | Injection, broken auth/authz, secrets, unsafe deserialisation, SSRF | `Finding[]` with CWE id and scanner rule id as evidence |
| Code Quality | Diff, complexity metrics, duplicate-block hashes | Duplication, long functions, naming, dead code | `Finding[]` with category `quality` |
| Performance | Diff, loops and DB-call locations from Tree-sitter | N+1 queries, nested loops over large data, repeated I/O, memory growth | `Finding[]` with category `performance` |
| Test Generation | Changed functions, their signatures, existing tests | Missing unit and edge-case tests | `TestSuggestion[]` (pytest code, which is **never run** automatically) |
| Review Verification | All findings plus the original code | Duplicates, unsupported claims, wrong line numbers, inflated severity | Final, ranked `Finding[]` with a confidence score |

---

## 6. Technology choices (and the interview answer for each)

| Choice | Why | Alternative considered |
|---|---|---|
| **FastAPI** | Async, automatic OpenAPI docs, Pydantic validation built in | Django (heavier), Flask (no built-in validation) |
| **Pydantic v2** | One schema for request validation, LLM structured output, and settings | marshmallow |
| **SQLAlchemy 2 + Alembic** | Typed ORM and versioned migrations | Raw SQL (no migrations), Django ORM |
| **PostgreSQL + pgvector** | Relational data and vector search in one database, so one backup and one transaction | Pinecone or Qdrant (another service to run) |
| **Redis + Celery** | Mature job queue with retries and rate limits | RQ (simpler, fewer features), Kafka (overkill) |
| **LangGraph** | Explicit graph of nodes, parallel fan-out, checkpoints, conditional edges | A plain LangChain chain (no parallelism or resumable state) |
| **Gemini API** | Large context window for big diffs and native JSON-schema output | Others; the agent layer hides the provider behind one interface |
| **Tree-sitter** | Fast, language-agnostic parsing into syntax trees, so we can find functions and loops without running code | Python `ast` (Python only) |
| **Semgrep + Bandit** | Deterministic, rule-based evidence that LLMs lack | CodeQL (needs a build, heavier) |
| **MCP** | A standard protocol to expose read-only tools with explicit permissions | Ad-hoc function calling |
| **Next.js + Tailwind + shadcn/ui + Recharts** | Modern React with fast UI building and charts | Vite SPA |
| **Docker Compose + EC2 + Nginx** | Reproducible environments with simple, cheap deployment | ECS or Kubernetes (more ops work) |

---

## 7. Data model (built in Phase 2)

`users` 1─* `github_installations` 1─* `repositories` 1─* `pull_requests` 1─* `review_runs` 1─* `agent_executions`
`review_runs` 1─* `findings`, `review_runs` 1─* `test_suggestions`, `audit_logs` (actor, action, target, metadata), `rag_documents` 1─* `rag_chunks` (embedding `vector(768)`).

---

## 8. Development roadmap

| Phase | Goal | Demonstrable result |
|---|---|---|
| 1 | Project setup | Repo layout, Docker Postgres+pgvector+Redis, FastAPI health checks, Next.js status page, CI |
| 2 | FastAPI and database | SQLAlchemy models, Alembic migrations, CRUD services, JWT auth skeleton |
| 3 | GitHub integration | GitHub App and OAuth, signed webhooks, Celery task, fetch PR diff and files |
| 4 | Static scanners | Tree-sitter parsing, Semgrep and Bandit in a sandboxed subprocess, normalised results |
| 5 | AI agents | Six agents with Gemini, structured outputs, unit tests with a mocked LLM |
| 6 | LangGraph orchestration | Full graph with parallel agents, retries, checkpoints, and a stored report |
| 7 | RAG and MCP | Guideline ingestion, pgvector retrieval with citations, MCP tool server |
| 8 | Frontend dashboard | Auth, repos, PRs, live progress, findings, tests, history, settings |
| 9 | Integration testing and security | Vulnerable and safe fixtures, false-positive and false-negative evaluation, rate limiting, audit logs |
| 10 | Docker and AWS | Production Dockerfiles, Compose, Nginx and HTTPS on EC2, GitHub Actions deploy |

Each phase ends with tests passing, a Git commit, and README updates. The next phase starts only after you confirm your local results.
