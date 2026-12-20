---
source: OWASP Top 10
title: Broken Access Control and Authentication
url: https://owasp.org/Top10/A01_2021-Broken_Access_Control/
agents: security
cwe: CWE-285, CWE-862, CWE-863, CWE-639, CWE-287, CWE-347
---
## Missing authorisation checks
Every endpoint that reads or changes data must check that the current user may access that specific record, not only that they are logged in. A common bug is loading an object by the id in the URL without filtering by owner (insecure direct object reference), so changing the id exposes other users' data. Enforce checks on the server, deny by default, and centralise them in one dependency or service function.

## Authentication tokens
Verify JWT signatures with an explicit algorithm list (never accept `none`, never let the token choose the algorithm), check expiry, and keep secrets long and random. Do not disable verification (`verify=False`, `options={"verify_signature": False}`). Store session tokens in `HttpOnly`, `Secure`, `SameSite` cookies where possible.

## Other common mistakes
Turning off TLS certificate verification (`verify=False`, `rejectUnauthorized: false`), permissive CORS with credentials, debug mode enabled in production, and admin functions hidden only by not linking to them.
