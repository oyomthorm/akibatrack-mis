# ADR-0012: `SET LOCAL app.current_tenant` via Interpolated Integer



- **Status:** Accepted, implemented in Phase 0

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Tech Lead

- **Related:** ADR-0002 (multi-tenancy), ADR-0011 (roles exception)



---



## Context



Postgres Row-Level Security policies reference a session variable:



```sql

USING (tenant_id = current_setting('app.current_tenant', true)::bigint)

```



Before executing any query against a tenant-scoped table, the

application must set that variable for the current connection. Our

first implementation used a bind parameter, in the natural style used

everywhere else in the codebase:



```python

db.session.execute(

&#x20;   text("SET LOCAL app.current_tenant = :t"),

&#x20;   {"t": tenant.id},

)

```



This failed at runtime with:



```

psycopg.errors.SyntaxError: syntax error at or near "$1"

LINE 1: SET LOCAL app.current_tenant = $1

```



Postgres parses the `SET` command **before** bind parameters are

substituted. Bind parameters are a query-level feature (they belong to

prepared statements); `SET` is a utility command, not a query, so it

does not accept them.



The same restriction applies to:



- `SET SESSION ...`

- `SET LOCAL ...`

- `ALTER ROLE ... SET ...`

- Any other `SET`-style command



This is a Postgres-level rule, not a driver limitation. psycopg,

SQLAlchemy's `text()`, and even the raw wire protocol all reject bind

parameters in `SET`.



---



## Decision



Interpolate a **validated integer** into the SQL string:



```python

def _set_db_tenant(tenant_id: int) -> None:

&#x20;   tid = int(tenant_id)  # raises ValueError/TypeError on bad input

&#x20;   db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))

```



Rules that apply everywhere this pattern is used:



1. **Always call `int()` first.** `int(tenant_id)` accepts only strings

&#x20;  that look like an integer or an actual integer object. Any other

&#x20;  input raises immediately, before any SQL is built.

2. **Never interpolate a raw string.** No f-string of `tenant.id`

&#x20;  without `int(...)`. No f-string of anything user-supplied.

3. **Never inline other values this way.** For any other variable

&#x20;  (string, date, etc.), use bind parameters — the `SET` exception is

&#x20;  the only place where interpolation is acceptable.

4. **Add a length sanity check.** `int()` bounds the string to digits

&#x20;  and a sign; a range check is optional but cheap.



The full helper:



```python

def _set_db_tenant(tenant_id: int) -> None:

&#x20;   """Inform Postgres which tenant this transaction belongs to.



&#x20;   SET LOCAL does not accept bind parameters, so we interpolate a

&#x20;   validated integer. int() raises on any non-integer input.

&#x20;   """

&#x20;   tid = int(tenant_id)

&#x20;   if not (0 < tid < 2**63):

&#x20;       raise ValueError(f"Invalid tenant id: {tenant_id!r}")

&#x20;   db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))

```



Call sites:



- `app/__init__.py` — `before_request` hook, once per request with a

&#x20; resolved tenant.

- `app/core/tenancy/provisioning.py` — after the tenant row is flushed

&#x20; and before tenant-scoped rows are inserted.

- `tests/security/test_rls_enforced.py` — inside the test, to simulate

&#x20; a request-time context.

- `check.py` — dev-time diagnostic.



---



## Why `SET LOCAL` and not `SET`



Postgres has two session variable scopes:



| Command | Scope | Lifetime |

|---|---|---|

| `SET x = value` | Session | Until the session ends or is reset |

| `SET LOCAL x = value` | Transaction | Until the current transaction commits or rolls back |



We use `SET LOCAL` because:



- **Connection pooling.** PgBouncer and SQLAlchemy both reuse

&#x20; connections across requests. A session-level `SET` would leak into

&#x20; the next request on the same connection. `SET LOCAL` is automatically

&#x20; cleared at the end of the transaction.

- **Safety.** If a request handler throws, the transaction rolls back

&#x20; and the setting is gone. No cleanup code required.

- **Correctness.** Inside a request, all queries run in the same

&#x20; transaction, so the setting persists for the request's lifetime and

&#x20; disappears before the connection is returned to the pool.



The trade-off: `SET LOCAL` is only in effect inside a transaction. In

SQLAlchemy 2.x, a `session.execute(...)` opens a transaction implicitly,

so a subsequent query within the same session shares that transaction.

This is what makes the pattern safe.



---



## Consequences



### Positive



- **Works.** `SET LOCAL` with an integer literal is accepted by Postgres

&#x20; without any special configuration.

- **No SQL injection risk.** `int()` accepts only a numeric Python value

&#x20; or a string of digits with an optional sign. There is no way to

&#x20; include a semicolon, a comment, or a keyword.

- **Simple.** Two lines of code, no helper library required.

- **Self-documenting.** The f-string signals "this value is safe to

&#x20; inline"; a comment explains why.



### Negative



- **Looks like SQL injection at first glance.** A reviewer who sees

&#x20; `text(f"SET LOCAL ... = {tid}")` may flag it. Mitigations:

&#x20; - The helper `_set_db_tenant` centralizes the pattern and documents

&#x20;   why it is safe.

&#x20; - The `int()` call is on the same line as the interpolation, so the

&#x20;   validation is obvious.

&#x20; - This ADR is the canonical reference; link to it from any code

&#x20;   review that raises the concern.

- **Static analysis tools may complain.** Some SAST rules flag any

&#x20; f-string in `text(...)`. We accept a small number of false positives

&#x20; here because the alternative (dynamic SQL via `EXECUTE`) is worse.

- **Not portable to databases without the same behaviour.** SQLite

&#x20; accepts bind parameters in `SET`-equivalents, but does not support

&#x20; RLS anyway. This code path is Postgres-only.



### Neutral



- The pattern appears in four places. Copy-pasting it three times is

&#x20; fine; the `_set_db_tenant` helper is not exported beyond its module.



---



## Alternatives rejected



### Alternative A — Use `set_config()` instead of `SET`



Postgres provides a function form:



```sql

SELECT set_config('app.current_tenant', $1, true);

```



- `set_config(name, value, is_local)` — the third parameter, when true,

&#x20; is equivalent to `SET LOCAL`.

- **This does accept bind parameters.**



Rejected for Phase 0 because:



- It is one more concept for developers to learn.

- The `SET LOCAL` form is the one documented in most RLS tutorials; a

&#x20; developer reading the code later will recognize it immediately.

- The `int()` interpolation is safe and simple.



**Worth reconsidering** if we find the interpolation pattern causes

confusion during code review. Switching to `set_config` is a one-line

change in `_set_db_tenant`.



### Alternative B — Use a Postgres role per tenant



Create a database role per tenant and `SET ROLE` before each request.



Rejected because:



- Thousands of roles is unwieldy in Postgres.

- Role-based grants do not provide row filtering; the app would still

&#x20; need per-tenant policies.

- Adds a database object per tenant — the exact thing shared-schema

&#x20; multi-tenancy avoids.



### Alternative C — Session-level `SET` with explicit cleanup



Set the variable once per request and reset it at the end.



Rejected because:



- Connection pooling means a leak is invisible until the next request

&#x20; fails.

- Every code path (success, exception, timeout, worker crash) must

&#x20; clean up. Too easy to get wrong.

- `SET LOCAL` already does the cleanup automatically at transaction

&#x20; boundaries.



### Alternative D — Do not use session variables



Pass `tenant_id` as an explicit filter on every query and forego RLS.



Rejected because that removes the database-level safety net (see

ADR-0002).



### Alternative E — Middleware that uses a bind parameter for everything



Not possible: `SET` is Postgres's exception, not ours.



---



## Implementation snapshot



The helper lives in `app/core/tenancy/provisioning.py` and is called

from:



| File | Context |

|---|---|

| `app/__init__.py` | `before_request` |

| `app/core/tenancy/provisioning.py` | After flushing a new tenant |

| `tests/security/test_rls_enforced.py` | Test setup |

| `check.py` | Dev diagnostic |



Verified on PostgreSQL 17:



```sql

-- as sacco, no context:

SELECT COUNT(*) FROM users;   -- 0



-- after SET LOCAL app.current_tenant = 1:

SELECT COUNT(*) FROM users;   -- tenant 1's users only

```



The `SET LOCAL` value is cleared at transaction end; the next connection

checkout starts with no tenant context.



---



## Linting



`ruff` does not flag f-strings in `text(...)` by default. If a future

linter does, add a scoped ignore comment in the helper:



```python

db.session.execute(  # noqa: S608

&#x20;   text(f"SET LOCAL app.current_tenant = {tid}")

)

```



Do not suppress the rule project-wide — this is the only place where

string-interpolated SQL is acceptable.



---



## Revisit criteria



This decision should be revisited if:



- A linter or static analyzer starts flagging the pattern and the noise

&#x20; outweighs the simplicity benefit.

- Postgres changes `SET` to accept bind parameters (no sign of this on

&#x20; the roadmap).

- We need to set more than one session variable per request. At that

&#x20; point, a helper like `apply_tenant_context(conn, tenant_id)` that

&#x20; issues a combined `set_config` call becomes more attractive.



---



## References



- ADR-0002 — Multi-tenancy via shared DB + RLS

- ADR-0011 — The `roles` table is not RLS-protected

- `docs/07_multi_tenancy.md` — §3.3 (why SET LOCAL and not a bind)

- `app/core/tenancy/provisioning.py`

- `app/__init__.py`

- PostgreSQL documentation: SET, set_config, Row Security Policies

