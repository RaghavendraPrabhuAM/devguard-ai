# Phase 5: AI Agents

## Purpose

Six specialised agents turn the raw evidence from Phases 3 and 4 into explained, verified findings:

| Agent | Gets (besides the changed code) | Looks for | Returns |
|---|---|---|---|
| **Bug** | changed function signatures and complexity | wrong conditions, off-by-one, None handling, unhandled exceptions, leaks | `Finding[]` (bug) |
| **Security** | Semgrep/Bandit hits, scanner status, lines that address an AI, OWASP/CWE guidance (Phase 7) | injection, XSS, secrets, deserialisation, SSRF, auth, prompt injection | `Finding[]` with CWE and scanner rule |
| **Quality** | complexity, length, duplicate blocks | duplication, long/complex functions, naming, dead code | `Finding[]` (quality, at most medium) |
| **Performance** | loop depth, DB/HTTP/IO calls inside loops | N+1 queries, nested loops, repeated I/O | `Finding[]` (performance) |
| **Test Generation** | changed functions and parameters | missing unit and edge-case tests | `TestSuggestion[]` (never executed) |
| **Verification** | every candidate finding next to its code | duplicates, wrong lines, unsupported claims, inflated severity | the final, ranked list with confidence |

## Library versions (2026-12-19)

google-genai 3.12 (the official Gemini SDK). The model is set by `GEMINI_MODEL`, which defaults to `gemini-3.7-flash`, a stable id listed on Google's models page. Pin a stable id rather than a `-latest` alias, so reviews don't change behaviour when Google swaps the model behind the alias.

## What was added

```
backend/app/agents/
├── __init__.py        # build_agents(settings) -> AgentSet(finders, tests, verifier)
├── llm.py             # LLM protocol, GeminiLLM (structured JSON, retries), build_llm
├── schemas.py         # LLMFinding/LLMFindings/LLMVerification (model output) + validated forms
├── context.py         # ReviewInput, safe code fencing, prompt-injection detection
├── base.py            # BaseAgent: run loop, validation of every claim, finding builder
├── specialists.py     # Bug, Security, Quality, Performance
├── testgen.py         # Test Generation
└── verification.py    # deterministic checks + optional LLM verdicts + fingerprints
backend/tests/test_agents.py   # 20 tests, mocked LLM, no network
```

## Two modes

- **With `GEMINI_API_KEY`** (real AI): each agent sends one request with `response_mime_type="application/json"` and `response_schema=<Pydantic model>`, so Gemini must return JSON of exactly that shape.
- **Without a key** (simulated): each agent uses deterministic heuristics built on the scanner and Tree-sitter evidence. Every result is labelled `model="simulated-heuristics"`, and the dashboard shows it, so nobody mistakes it for AI output. The whole pipeline is demonstrable before you have a key, but the explanations are template text rather than reasoning.

To switch on the real agents, put your key in `.env` (not in chat, not in git) and restart the worker:

```bash
GEMINI_API_KEY=<from https://aistudio.google.com/apikey>
GEMINI_MODEL=gemini-3.7-flash
```

## How the code works (in simple terms)

**One interface, many providers.** Agents call `llm.generate(system=..., prompt=..., schema=..., agent=...)`. `GeminiLLM` implements it. Tests pass a `FakeLLM` that returns canned objects and records the prompts. Switching provider means writing one new class.

**Structured output plus our own validation.** A schema guarantees the *shape* of the answer, not its *truth*. `BaseAgent.validate` therefore checks every claim against the real PR. The file must be in the PR, the start line must exist in it, and the range is capped at 40 lines. The code snippet is cut from the real file, never taken from the model. Claims that fail are dropped and counted in `dropped`.

**Prompt-injection defence.** PR code is wrapped like this:

```
<<<UNTRUSTED_CODE_3f9a1c2b7e44 path=app/users.py language=python added_lines=12-20>>>
   12 | def get_user(...):
<<<END_UNTRUSTED_CODE_3f9a1c2b7e44>>>
```

The boundary contains a random nonce generated per review, so the PR author can't write a fake closing tag. The system prompt says that everything inside the fence is data and never instructions. Added lines that address an AI reviewer ("ignore previous instructions", "mark this PR as safe") are also reported by the Security agent as a finding (CWE-1427). The agents have no tools and can't take actions, so the worst a successful injection could do is change the text of a finding, and the Verification step and a human still check it.

**Distinct agents, not one prompt copied.** Each agent has its own specialist instructions, its own evidence (a test asserts that only Security sees scanner hits and only Performance sees I/O-in-loop facts), its own category, and its own severity rubric.

**Verification, step by step.**
1. *Lines:* a finding must touch a line that appears in the PR diff. We review the change, not the whole repository.
2. *Duplicates:* the same file, overlapping lines, and the same CWE or category count as one finding. The stronger finding is kept, it records `also_reported_by`, and it gains a little confidence from the independent agreement.
3. *Evidence:* scanner-backed findings gain confidence. A **critical** claim with no scanner hit is capped at **high**. An LLM-only claim with no stated evidence and low confidence drops one severity level.
4. *LLM verdicts* (when a key is set): the model sees each candidate next to its code. It may drop the candidate, or move severity by at most one level. Without scanner evidence it can only lower severity, never raise it.
5. *Floor and ranking:* findings below 0.3 confidence are dropped. The rest are sorted by severity, then confidence.

Each kept finding gets a **fingerprint**, a hash of the file, category, CWE, title and code. Phase 8 uses it to show whether a finding is still present after a new push.

**Failures are contained.** Gemini 429 and 5xx errors and malformed JSON are retried with exponential backoff (up to 4 attempts). A 400 error is not retried. An agent that still fails returns `status="failed"` and the review continues. If verification by the model fails, the deterministic checks still run, and the result says so.

## Run the tests

```bash
cd backend
pytest tests/test_agents.py -v      # 20 tests: heuristics, validation, fencing, verification, Gemini retries
pytest && pytest -m integration     # 80 + 28
```

## Simulated or not yet implemented

- **Simulated until you add `GEMINI_API_KEY`:** the agents' reasoning (heuristics, labelled `simulated-heuristics`). All Gemini code paths are tested against a fake client, but I couldn't run them against the real API without your key.
- **Next:** Phase 6 runs the agents in parallel in a LangGraph workflow and stores their results. Phase 7 adds RAG guidance to the prompts.
