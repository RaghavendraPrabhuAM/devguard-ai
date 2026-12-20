---
source: DevGuard Performance Guide
title: N+1 Queries and I/O in Loops
url: https://docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html
agents: performance
cwe:
---
## N+1 queries
Loading a list of rows and then running one more query per row (often hidden behind a lazy-loaded ORM relationship) turns one round trip into N+1. With 1,000 rows that is 1,001 queries. In SQLAlchemy use `selectinload()` or `joinedload()` for relationships you will access, or fetch related rows in one `IN (...)` query. In Django use `select_related`/`prefetch_related`. In Node ORMs use `include`/eager loading.

## HTTP and file I/O inside loops
Calling an API, reading a file or opening a connection inside a loop multiplies latency. Batch requests where the API allows it, cache results that repeat, reuse one client or connection pool, and run independent requests concurrently with a bounded pool.

## Algorithmic complexity
Nested loops over the same collection are O(n²). Replace inner lookups with a dict or set built once. Avoid repeated `list.index`, `x in list` or string concatenation in a loop over large inputs.
