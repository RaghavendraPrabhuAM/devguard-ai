---
source: DevGuard Quality Guide
title: Maintainable Code
url: https://peps.python.org/pep-0008/
agents: quality
cwe:
---
## Function size and complexity
Keep functions focused on one job. Functions over about 50 lines or with cyclomatic complexity above about 10 are hard to test and review; extract well-named helpers. Deep nesting can often be flattened with early returns.

## Duplication
Repeated blocks of logic drift apart over time and bugs get fixed in only one copy. Extract shared code into a function or module, but do not merge code that is only coincidentally similar.

## Naming and dead code
Use descriptive names for functions and variables; avoid single letters outside short loops. Remove commented-out code, unused imports and unreachable branches. Keep magic numbers in named constants.
