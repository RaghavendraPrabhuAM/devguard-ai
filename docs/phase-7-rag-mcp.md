# Phase 7: RAG Guidelines and MCP Tool Server

## Purpose

- **RAG:** before the agents run, DevGuard looks up secure-coding guidance that matches what this PR contains (scanner hits, CWE ids, function names) and puts it in each agent's prompt. Findings cite the guidance they relied on, with a link, so a reviewer can check the claim against a real reference.
- **MCP:** a small Model Context Protocol server gives AI assistants (Claude Desktop, Claude Code, IDE agents) **read-only** access to reviews, findings and the guideline search.

## Library versions (2026-12-20)

pgvector 0.5 (Python) with the `vector` extension, google-genai 3.12 (`gemini-embedding-001`), mcp 1.29. Semgrep pins `mcp` to 1.x, so the server uses the 1.x `FastMCP` API. Moving to mcp 2.x has to wait until Semgrep allows it.

## What was added

```
backend/app/rag/
├── knowledge/*.md   # 14 built-in guideline summaries (written for DevGuard, with links to the
│                    # OWASP cheat sheets, the OWASP Top 10s and CWE pages)
├── embeddings.py    # GeminiEmbedder (768-d, normalised) and the offline HashingEmbedder
├── ingest.py        # Markdown front matter -> sections -> chunks -> pgvector (idempotent)
└── retriever.py     # per-agent queries, cosine search, CWE boost, Guidance with citations
backend/app/mcp_server.py        # read-only MCP tools
backend/app/api/v1/guidelines.py # GET /guidelines, GET /guidelines/search
backend/tests/test_rag.py        # 11 tests (5 unit, 6 integration)
```

## Guideline documents

Every Markdown file has front matter, and each `## ` section becomes one chunk:

```markdown
---
source: OWASP Cheat Sheet Series
title: SQL Injection Prevention
url: https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html
agents: security          # which agents may receive it: security, bug, quality, performance, tests
cwe: CWE-89               # optional; findings with this CWE cite this document
---
## Use parameterised queries
...
```

The built-in set covers SQL injection, command injection, XSS, SSRF, hard-coded secrets, deserialisation, path traversal, weak cryptography and passwords, access control and JWTs, prompt injection, N+1 queries, error handling, code quality and testing. The texts are short summaries in our own words, not copies of the OWASP pages.

**Add your team's rules:** put `.md` files in a folder and run `python -m app.rag.ingest path\to\folder`. Re-running is safe: unchanged documents are skipped, edited ones are replaced.

## Retrieval

1. For each agent, build a query from its focus words, the PR title, the changed function names and, for the Security agent, the scanner messages and CWE ids.
2. Embed all five queries in one call.
3. Search pgvector (HNSW, cosine) for chunks that were made by the **same embedder** and are **tagged for that agent**.
4. Add 0.15 to chunks whose CWE matches a scanner hit, drop chunks below the embedder's threshold, and keep at most one chunk per document and `RAG_TOP_K` per agent.
5. A finding cites guidance whose CWE matches its own CWE. A finding without a CWE cites only the single best match.

If retrieval fails (for example a quota error), the review continues without guidance. RAG helps the agents but is never required.

### Two embedders

| | Gemini (`GEMINI_API_KEY` set) | Hashing (no key, and in tests) |
|---|---|---|
| Model | `gemini-embedding-001`, 768 dimensions, normalised | words and word pairs hashed into 768 buckets |
| Understands meaning | yes | no, only shared words |
| Threshold | cosine 0.60 | cosine 0.08 |

Each chunk stores the name of the embedder that made it, and searches only compare vectors from the same embedder. Switching embedders therefore needs a re-ingest (`make rag-ingest`), which is safe to run any time.

### Measured on this machine (Gemini embeddings)

| Query | Top result | Score |
|---|---|---|
| SQL query built with an f-string from request parameters | SQL Injection Prevention | 0.77 |
| subprocess.run with shell=True using a filename from the user | OS Command Injection Defense | 0.72 |
| requests.get on a URL taken from the request body | SSRF Prevention | 0.71 |
| yaml.load on uploaded file | Deserialization | 0.65 |
| loop calling the ORM for each order item | N+1 Queries (performance agent) | 0.71 |
| bare except that swallows errors | Error Handling (bug agent) | 0.74 |
| how do I bake a chocolate cake | *(nothing above the threshold)* | |

## REST API

```
GET /api/v1/guidelines                              # ingested documents and chunk counts
GET /api/v1/guidelines/search?q=...&agent=security&k=5
```

Both need a signed-in user.

## MCP server

| Tool | Returns |
|---|---|
| `list_repositories` | the user's connected repositories |
| `list_reviews(limit)` | recent review runs with severity counts |
| `get_review(review_id, min_severity)` | report and findings (description, fix, CWE, references) |
| `search_guidelines(query, agent, k)` | guideline chunks with source, URL and score |

Security model: all tools are marked `readOnlyHint`, none can change data or post to GitHub. The server acts as the one user named in `MCP_USER_EMAIL` and applies the same ownership checks as the REST API. It runs locally over stdio and is not exposed on the network. Tool descriptions warn the client that PR text is data, not instructions.

Claude Code / Claude Desktop config (`.mcp.json`):

```json
{"mcpServers": {"devguard": {
  "command": "D:/devguard-ai-phase1/devguard-ai/backend/.venv/Scripts/python.exe",
  "args": ["-m", "app.mcp_server"],
  "cwd": "D:/devguard-ai-phase1/devguard-ai/backend",
  "env": {"MCP_USER_EMAIL": "you@example.com"}}}}
```

## How to run

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.rag.ingest            # once, and after editing guidelines
.\.venv\Scripts\python.exe -m pytest -q tests\test_rag.py
.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_rag.py
$env:MCP_USER_EMAIL="you@example.com"; .\.venv\Scripts\python.exe -m app.mcp_server
```

The MCP server was also checked end to end: a real MCP client started it over stdio and listed the tools. It then read the dev database's reviews and searched the guidelines with Gemini embeddings.
