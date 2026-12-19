# Phase 4: Static Scanners

## Purpose

Give the AI agents hard, checkable evidence before they reason about anything:

- **Tree-sitter** parses each changed file into a syntax tree. From it we extract functions, parameters, length, cyclomatic complexity, loop nesting, calls made inside loops (N+1 candidates), and imports.
- **Duplicate detection** finds blocks of code that the PR copies from elsewhere in the PR.
- **Semgrep** (Python, JavaScript, TypeScript) and **Bandit** (Python) find known vulnerability patterns. They run in a **sandbox** and never execute PR code.
- Every result is **normalised** into one `ScannerFinding` shape: tool, rule, severity, CWE, file, lines, snippet, and whether it touches a changed line.

## Library versions (PyPI, 2026-12-19)

tree-sitter 0.27, tree-sitter-python 0.25, tree-sitter-javascript 0.25, tree-sitter-typescript 0.23, semgrep 1.190, bandit 1.9.4.

I chose the per-language grammar wheels over `tree-sitter-language-pack`. Version 2 of that pack downloads grammars at runtime, which doesn't belong in a sandboxed, offline worker.

## What was added

```
backend/app/scanners/
├── __init__.py        # run_static_analysis(): orchestrates everything below
├── models.py          # ScannerFinding, FunctionInfo, FileStructure, ScannerRun, StaticAnalysis
├── treesitter.py      # structure extraction for python / javascript / typescript / tsx
├── duplicates.py      # 6-line normalised window hashing
├── sandbox.py         # temp workspace + docker/local isolated execution
├── tools.py           # semgrep/bandit command lines + JSON normalisation
└── rules/devguard.yml # 18 offline Semgrep rules with CWE + OWASP metadata
infrastructure/scanner/Dockerfile   # the sandbox image (semgrep + bandit only)
backend/tests/fixtures/             # vulnerable_app.py, safe_app.py, vulnerable_api.js
```

## Sandbox design

PR code is untrusted. The scanners only read it, but a malicious repository could still try to attack the scanner itself, for example with a path like `../../.ssh/id_rsa`, a file that hangs a parser, or a rule that tries to reach the network. So:

| Defence | How |
|---|---|
| Path traversal | `safe_relative_path` rejects absolute paths, `..`, drive letters, backslashes and NUL bytes. Every target is re-checked against the workspace root after resolving. |
| Temporary workspace | `tempfile.mkdtemp`, text files only, deleted in `finally`. |
| **Docker mode** (preferred) | `--network none`, `--read-only`, tmpfs `/tmp` with `noexec`, code mounted `:ro`, `--cap-drop ALL`, `no-new-privileges`, non-root uid 10001, 256 pids, 1 GB RAM, 1 CPU. |
| Local mode (fallback) | No shell (`argv` list), a minimal environment (none of our secrets such as `DATABASE_URL` or `GEMINI_API_KEY` are inherited), the workspace as the working directory. |
| Runaway scans | A hard timeout (`SCANNER_TIMEOUT_SECONDS`, default 180 s). Semgrep also has a 30 s per-rule timeout and a 1 MB per-file cap. |
| No phoning home | Semgrep runs with `--metrics=off --disable-version-check` and bundled rules. Registry packs would need network access. |

`SCANNER_MODE=auto` (the default) uses Docker when the `devguard-scanner:1` image exists, and otherwise falls back to local mode. You can also force `docker`, `local` or `off`.

## Run it

```bash
cd backend && pip install -e ".[dev]"
docker build -t devguard-scanner:1 ../infrastructure/scanner   # optional: enables Docker mode
pytest                       # 60 unit tests (parsing, paths, normalisation; no scanners needed)
pytest -m integration        # + real Semgrep/Bandit on the fixtures, in local and docker mode
```

Try it by hand on the fixtures:

```bash
cd backend/tests/fixtures
semgrep scan --config ../../app/scanners/rules/devguard.yml --metrics=off --no-git-ignore .
bandit -r . -f screen
```

## Results on the fixtures

| File | Semgrep + Bandit find |
|---|---|
| `vulnerable_app.py` | SQL injection (CWE-89), `shell=True` (CWE-78), pickle and `yaml.load` (CWE-502), hard-coded key (CWE-798), MD5 (CWE-328), SSRF via `request.args` (CWE-918), Flask `debug=True` |
| `vulnerable_api.js` | SQL template string (CWE-89), `exec` with template (CWE-78), `innerHTML` (CWE-79), hard-coded secret (CWE-798), `jwt.decode` without verify (CWE-347) |
| `safe_app.py` (same features, written safely) | **no high or critical findings** |

Tree-sitter, on the same files, finds `orders_for()` and `loadAll()`, each running a DB query inside a loop (the N+1 pattern). The Performance agent uses that in Phase 5.

## How the code works (in simple terms)

**Why Tree-sitter rather than Python's `ast`?** Tree-sitter parses many languages with one API. It is error-tolerant, so half-written code still parses, and it never imports or runs the code. We walk the tree and count branch nodes (`if`, `elif`, `for`, `while`, `except`, `and/or`, ternaries) to get cyclomatic complexity. We also track how deeply loops are nested and which calls sit inside a loop. Calls are classified as `db`, `http`, `io` or `other` by name, for example `cursor.execute` → db and `requests.get` → http.

**Why both Semgrep and Bandit?** Bandit knows Python's standard library deeply. Semgrep has a pattern language that covers Python, JavaScript and TypeScript, plus taint mode (source → sink). That is how SSRF and path traversal are found: a value from `request.args` reaching `requests.get` or `open`. When both tools flag the same line for the same CWE, `_dedupe` keeps the more severe hit and notes the other tool.

**`in_diff`.** Each hit is marked by whether it touches a line the PR added. The agents focus on new problems, and the Verification Agent (Phase 5) drops findings on lines that aren't in the diff.

**A broken scanner is never "all clear".** If Semgrep's rules fail to parse, Semgrep still exits normally with zero results and only reports the problem in its `errors` list. We treat that as a **failed** scan. (I hit exactly this while building the rules: one YAML quoting mistake silently disabled every rule.) A test now checks the rule file, and `ScannerRun.status = "failed"` tells the agents that scanner evidence is missing.

## Testing checklist

1. `pytest`: 60 passed. `pytest -m integration`: all passed, including real Semgrep and Bandit runs on the fixtures.
2. (Optional) `docker build -t devguard-scanner:1 infrastructure/scanner`, then the docker-mode test runs too.
3. Start a review of a public PR: `GET /reviews/{id}` shows `summary.scanner_runs` and `summary.scanner_findings`.

## Simulated or not yet implemented

Nothing is simulated. Scanner results are stored in the run's `summary` for now. Phase 5's agents turn them into explained, verified findings.
