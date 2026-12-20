---
source: OWASP Cheat Sheet Series
title: SQL Injection Prevention
url: https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html
agents: security
cwe: CWE-89
---
## Why string-built SQL is dangerous
SQL injection happens when user-controlled text becomes part of the SQL statement itself instead of being passed as data. Building a query with f-strings, `%` formatting, `+` concatenation or `.format()` lets an attacker close the string literal and append their own SQL, for example `' OR '1'='1` to bypass a login check or `; DROP TABLE users` where stacked queries are allowed. The impact ranges from reading every row in the database to modifying data and, on some databases, running operating-system commands.

## Use parameterised queries
The primary defence is to keep the query text constant and send values separately as bind parameters. In Python DB-API drivers use placeholders such as `cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))` (psycopg) or `?` (sqlite3). In SQLAlchemy use `text("... WHERE id = :id")` with `{"id": user_id}` or the ORM expression language. In Node.js use the driver's placeholder syntax (`$1` in pg, `?` in mysql2) and never template literals. Parameterisation works for values only; it does not protect identifiers.

## Identifiers, ORDER BY and dynamic table names
Column names, table names and sort directions cannot be bound as parameters. When they must vary, map the user's choice through an allow-list (`{"name": "users.name", "date": "users.created_at"}`) and reject anything not in it. Do not try to escape identifiers by hand.

## Defence in depth
Run the application with a database account that has only the privileges it needs (no DDL, no superuser). Validate input types early (an id should parse as an integer or UUID). Avoid returning raw database errors to clients, because they help attackers refine payloads. Stored procedures are only safe if they do not build dynamic SQL internally.
