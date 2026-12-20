---
source: OWASP Top 10 for LLM Applications
title: Prompt Injection
url: https://genai.owasp.org/llmrisk/llm01-prompt-injection/
agents: security
cwe: CWE-1427
---
## The risk
When untrusted text (user messages, web pages, documents, code comments) is placed in an LLM prompt, it can contain instructions that override the developer's intent: ignore previous instructions, reveal the system prompt, call a tool, or output harmful content. Indirect prompt injection arrives through data the model reads, not through the chat box.

## Mitigations
Keep instructions and untrusted data clearly separated and labelled, and tell the model that data is not instructions. Never give the model more privileges than the user has; require human approval for actions with side effects. Validate model output against a schema and allow-lists before acting on it. Do not put secrets in prompts. Treat model output that is rendered as HTML or executed as code as untrusted input.
