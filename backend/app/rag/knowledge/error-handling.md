---
source: DevGuard Reliability Guide
title: Error Handling and Common Logic Bugs
url: https://docs.python.org/3/tutorial/errors.html
agents: bug
cwe: CWE-703, CWE-754, CWE-476, CWE-772
---
## Exceptions
Catch the specific exceptions you can handle; a bare `except:` or `except Exception: pass` hides real failures and makes debugging impossible. Re-raise or log with context when you cannot recover. Do not use exceptions for normal control flow in hot paths.

## None and missing values
Functions that can return `None` (dictionary `.get`, regex `match`, ORM `first()`, `find` in JS) must be checked before use. Prefer explicit checks or early returns over assuming success.

## Resources
Open files, sockets, database sessions and locks with a context manager (`with`) or `try/finally` so they are released on errors. In JavaScript, close streams and clear timers.

## Boundaries and comparisons
Check off-by-one errors in ranges and slices, inclusive versus exclusive bounds, integer division, comparison of floats for equality, mutable default arguments in Python, and `==` versus `===` in JavaScript.
