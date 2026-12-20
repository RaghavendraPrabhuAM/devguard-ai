# Phase 8: Frontend Dashboard

## Purpose

A web dashboard where a developer signs in and connects repositories. They can start a review, watch it run live, read the findings with their evidence and references, approve or dismiss each one, and publish the approved ones to GitHub. The dashboard also covers suggested tests, review history, the guideline search and the audit log.

## Library versions (2026-12-20)

Next.js 16.5.3 (App Router, Turbopack, Cache Components, Partial Prefetching), React 19.3, Tailwind CSS 4.3. No other UI or data libraries were added.

## Pages

| Route | What it shows |
|---|---|
| `/` | Landing page and system status (API, PostgreSQL, pgvector, Redis) |
| `/login` | Email/password sign-in and registration; "Continue with GitHub" when OAuth is configured |
| `/auth/callback` | Receives the DevGuard token from the GitHub OAuth redirect (URL fragment), then clears it from the address bar |
| `/dashboard` | Totals, findings by severity, recent reviews (refreshes while a review is running), system status |
| `/repositories` | Connected repositories, add a public repository, link to install the GitHub App |
| `/repositories/[id]` | Pull requests, "Run review" by PR number, auto-review on/off, the repository's reviews |
| `/reviews` | Paged review history |
| `/reviews/[id]` | Live pipeline progress (polls every 2 s while running), summary numbers, simulated-mode banner, and four tabs: **Findings** (severity filter, code, suggested fix, references, Approve/Dismiss/Reset, select and **Publish to GitHub**), **Tests** (copyable test code), **Agents & scanners** (model, tokens, latency, scanner status, skipped files, what the verifier dropped and why) and **Report** |
| `/guidelines` | Semantic search over the RAG knowledge base, and the list of ingested documents |
| `/settings` | Account, GitHub integration status (no secrets shown), your audit log, sign out |

## Structure

```
frontend/
├── app/
│   ├── (app)/layout.tsx            # signed-in shell (navigation + auth guard)
│   ├── (app)/<route>/page.tsx      # thin server pages: <Suspense><View/></Suspense>
│   ├── login/, auth/callback/, page.tsx
├── components/
│   ├── app-shell.tsx               # top navigation, sign-out, redirect to /login
│   ├── ui.tsx                      # Card, Button, badges, spinner, helpers
│   └── views/*.tsx                 # one client component per page
├── lib/hooks.ts                    # useToken (useSyncExternalStore), useApi (load + poll)
└── services/api.ts                 # typed API client and token storage
```

The API is called from the browser with a bearer token. Pages are thin server components that wrap a client view in `<Suspense>`, as Cache Components requires for components that read the URL (`useParams`, `useSearchParams`). The signed-in layout always renders `{children}`, so Next.js can check every page for instant navigation.

## Security decisions

- **Nothing is rendered as HTML.** Finding text, code, fixes, test code and the report are all written by a model or taken from the PR. They are shown as plain text (`<pre>`, text nodes). The app never uses `dangerouslySetInnerHTML`, and links are rendered only for `https://` URLs.
- The access token is kept in `localStorage` so it survives reloads. Because no untrusted HTML is ever rendered, script injection, the main risk of this choice, has no way in. A 401 response clears the token and returns the user to the sign-in page.
- After GitHub sign-in, the token arrives in the URL **fragment**. The fragment is never sent to a server, and the page removes it from the address bar and history straight away.
- Publishing always needs three human clicks (approve, select, publish). The backend enforces the same rules (approved only, GitHub App installed, PR head unchanged) and its error messages are shown as they are.

## Backend additions in this phase

- Review runs now include `repository_full_name`, `pr_number`, `pr_title` and `pr_url`, loaded eagerly with no extra query per row.
- **CWE citations:** after verification, every finding with a CWE but no reference gets the knowledge-base document tagged with that CWE (exact match, not a similarity guess). In the demo review, 13 of the 16 findings now link to a guideline.
- **Test suggestions:** models often give the test file's path (`tests/test_users.py`) instead of the source file's path. These are now mapped back to the changed source file instead of being dropped. The demo review went from 0 to 3 suggestions.
- **`python -m app.demo`** creates the repository `devguard-demo/vulnerable-shop` with one PR of deliberately vulnerable Python and JavaScript, and reviews it through the real workflow. Only GitHub is replaced by an in-memory stand-in, so the whole dashboard can be tried before a GitHub App exists. Publishing from the demo is refused, because the demo PR does not exist on GitHub.

## Checked on this machine

With real Gemini (`gemini-3.5-flash-lite`), the demo review took 21 s and used about 21,000 tokens. It reported 16 findings: 12 high and 4 medium, covering SQL injection, command injection, pickle and YAML deserialisation, SSRF, Flask debug mode, JWT without verification, an off-by-one loop, an async forEach bug, an N+1 query, hard-coded secrets, MD5 passwords and XSS. The verifier dropped 3 duplicates. The browser check covered sign-in, the dashboard, repositories, the review page (approve, select and publish, with the expected "install the GitHub App" refusal), guideline search, settings and the mobile width. `npm run lint` and `npm run build` pass with no errors.

## How to run

```powershell
docker compose up -d
cd backend; .\.venv\Scripts\uvicorn.exe app.main:app --port 8000      # terminal 1
cd backend; .\.venv\Scripts\celery.exe -A app.workers.celery_app worker -l info --pool=solo   # terminal 2
cd frontend; npm run dev                                                # terminal 3
cd backend; .\.venv\Scripts\python.exe -m app.demo --email you@example.com   # optional demo data
```

Open http://localhost:3000, register, then run the demo command with the same email.
