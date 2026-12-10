# ADR-0016: `after_begin` Listener Re-Applies RLS Context

- **Status:** Accepted, implemented in Phase 0
- **Date:** Phase 0 sign-off
- **Deciders:** Architect, Tech Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB + RLS)
  - ADR-0012 (`SET LOCAL` via interpolated integer)
  - ADR-0013 (`plans` and `plan_features` are not RLS-protected) —
    unrelated decision, but the two ADRs share the same authoring
    session and were previously confused by number
  - ADR-0015 (signup lifecycle) — references this ADR for
    out-of-request provisioning behaviour

> **Renumbering note.** This ADR was originally filed as
> `0013-rls-after-begin-listener.md`, colliding with
> `0013-plans-not-rls.md`. It was renamed to `0016` in Phase 1 Part 3.
> If you find any document still calling this "ADR-0013" in the context
> of the `after_begin` listener, it is stale and should point here.

---

## Context

Tenant isolation is enforced at two layers (ADR-0002):

1. **SQLAlchemy** — auto-filter by `tenant_id` on reads, auto-stamp on
   writes, driven by a contextvar.
2. **Postgres Row-Level Security** — every tenant-scoped table has a
   policy that compares `tenant_id` to
   `current_setting('app.current_tenant')`.

The second layer requires the app to inform Postgres which tenant is
current on every connection. That is done with:

```sql
SET LOCAL app.current_tenant = <int>;
```

The problem is that **`SET LOCAL` is transaction-scoped**. It lasts
only until the end of the current transaction. The moment a
`COMMIT` or `ROLLBACK` occurs, Postgres resets the setting. The next
statement on the same session starts a new transaction with **no**
`app.current_tenant`, so RLS:

- Returns **zero rows** on reads (silent, dangerous).
- Raises `InsufficientPrivilege` on writes (noisy, we noticed this
  during Phase 0).

This bit us repeatedly in Phase 0:

1. **Provisioning** — `provision_tenant` set `SET LOCAL`, created the
   tenant row, and flushed. The `COMMIT` at the end of the function
   cleared the setting. Any subsequent write in the same request
   context (rare, but possible) would have had no tenant context.

2. **Tests** — every `db.session.commit()` cleared the setting. Tests
   that wrote a user, committed, then read something had to reissue
   `SET LOCAL` manually. Every test became a small ceremony:
   `set_tenant(...)`, `SET LOCAL`, do work, `commit()`, `SET LOCAL`
   again, read. Easy to forget; hard to debug when forgotten.

3. **Login flow** — Flask-Login loads a `User` after a prior commit
   expired it. The refresh SELECT ran with no tenant context (because
   `before_request` only set it once, at the start of the request, and
   the login logic committed once in between). Result:
   `ObjectDeletedError`, because RLS returned zero rows for a user
   that exists.

The obvious but insufficient answer is: "just reissue `SET LOCAL`
after every commit." That's error-prone. There are many commits in a
request (audit, session, provisioning, and later: savings, loans,
GL postings). Every one silently clears the tenant context. Keeping a
mental list of "places that need re-`SET LOCAL`" is not workable.

---

## Decision

Register a **global `after_begin` listener** on the SQLAlchemy
session. It re-issues `SET LOCAL app.current_tenant` **every time a
new transaction begins** — which happens exactly once per commit /
rollback boundary.

The listener is installed once, in the app factory:

```python
from sqlalchemy import event, text


@event.listens_for(db.session, "after_begin")
def _apply_tenant_on_begin(session, transaction, connection):
    from app.core.tenancy.context import get_tenant_id
    tid = get_tenant_id()
    if tid is not None:
        connection.execute(
            text(f"SET LOCAL app.current_tenant = {int(tid)}")
        )
```

Location: `app/__init__.py` inside `create_app`, right after
`db.init_app(app)`.

### How it interacts with `before_request`

The `before_request` hook still resolves the tenant and sets the
contextvar (`set_tenant`). That's the source of truth. The
`after_begin` listener reads the contextvar and issues the SQL.

Both are needed:

- `before_request` sets the **application-side** context (contextvar)
  so that the SQLAlchemy auto-filter on SELECT knows what to add.
- `after_begin` sets the **database-side** setting (`app.current_tenant`)
  so that Postgres RLS lets rows through.

The listener fires on the first statement of the request (because the
session opens a transaction then), and again after every commit. On
every fresh transaction, `app.current_tenant` is set before any
tenant-scoped statement runs.

### Why `after_begin` and not `before_execute`

- `before_execute` fires on every statement, including the `SET LOCAL`
  itself if not guarded. That is wasteful and recursive.
- `after_begin` fires once per transaction, at the perfect moment:
  right after the transaction opens, before any user SQL runs.
- It's a documented SQLAlchemy event for exactly this purpose.

### Why `SET LOCAL` and not `SET` (session-level)

Covered in ADR-0012, but worth restating: `SET LOCAL`'s transaction
scope is the **safety guarantee**. If a request raises, the
transaction rolls back, and the setting is gone. Session-level `SET`
would leak across requests on a pooled connection.

The `after_begin` listener makes `SET LOCAL` compatible with pooled
connections and multiple commits per request.

---

## Consequences

### Positive

- **RLS context survives commits.** No more "reissue `SET LOCAL` after
  every commit" in application code, tests, or scripts.
- **Single point of truth.** The contextvar drives both SQLAlchemy's
  filter and Postgres's RLS. One setter, one behaviour.
- **Tests become natural.** `set_tenant(t)` is now enough — every
  subsequent commit re-applies `SET LOCAL` automatically via the
  listener.
- **Provisioning works without ceremony.** `provision_tenant` sets
  `set_tenant` once, and everything after (config, roles, GL, user)
  runs in correct context.
- **Login flow fixed.** The refresh SELECT after a commit runs with
  the correct tenant context. `ObjectDeletedError` disappears.
- **Future-proof.** New modules with new commits get correct
  behaviour for free. No "don't forget to re-SET LOCAL" footgun.

### Negative

- **Slightly more implicit behaviour.** A developer looking at a
  route handler sees no `SET LOCAL` in the code. The mechanism lives
  in the factory. Mitigation:
  - The listener is documented in `docs/07_multi_tenancy.md`,
    `docs/14_runbook.md`, and `docs/19_implementation_document.md`.
  - A code comment in `app/__init__.py` links to this ADR.
- **One more event listener at app startup.** Negligible
  performance cost (fires once per transaction).
- **Cost per transaction.** One extra round-trip to Postgres to set
  the session variable. For a service that already does 2–10 queries
  per transaction, this is under 5% overhead. Acceptable for the
  correctness guarantee.

### Neutral

- The `before_request` hook's `SET LOCAL` is now redundant. We left
  it in place: harmless, and it makes the request-time path explicit
  for readers. A future cleanup can remove it if desired.
- The listener uses `text()` with an interpolated integer, matching
  the pattern in ADR-0012. Same safety argument applies.

---

## Alternatives rejected

### Alternative A — Reissue `SET LOCAL` after every commit manually

The naive approach. Rejected because:

- Every commit site becomes a "did you remember?" checkpoint.
- Tests need explicit ceremony; real code needs discipline.
- The failure mode is silent (reads return zero rows).

We tried this in Phase 0 and it cost hours. Rejected on evidence.

### Alternative B — Use a session-scoped `SET`

`SET app.current_tenant = <id>` (no `LOCAL`) persists for the lifetime
of the connection. Then no listener is needed.

Rejected because:

- Connection pooling reuses connections across requests. A
  session-scoped setting leaks into the next request.
- Requires explicit cleanup on every path (success, exception,
  timeout, worker crash). Every one of those is a potential leak.
- The failure mode is a **cross-tenant data leak** — the worst
  possible bug in a multi-tenant financial system.

### Alternative C — Route every tenant-scoped query through a wrapper

A helper like `with_tenant(tid): session.query(...)` that opens a
transaction, sets the context, runs the query, and closes. Correct
but noisy; every call site needs the wrapper.

Rejected because it's the same discipline problem as A, just
differently shaped.

### Alternative D — Use a different connection per tenant

Create a fresh DB connection per request, set `app.current_tenant`,
run the whole request on that connection. No pooling.

Rejected because:

- Kills connection pooling — expensive at scale.
- PgBouncer in transaction mode means a single "logical" session
  spans multiple physical connections anyway.
- Doesn't help with multiple commits within a request.

### Alternative E — Custom SQLAlchemy dialect that injects `SET LOCAL`

Monkey-patch the dialect to prepend `SET LOCAL` to every transaction.

Rejected because:

- Deep, fragile, and hard to debug.
- Every SQLAlchemy upgrade risks breaking it.
- The `after_begin` listener achieves the same result with a
  documented public API.

---

## Implementation snapshot (Phase 0)

```python
# app/__init__.py — inside create_app()


db.init_app(app)
migrate.init_app(app, db)


from sqlalchemy import event as _event, text as _text


@_event.listens_for(db.session, "after_begin")
def _apply_tenant_on_begin(session, transaction, connection):
    from .core.tenancy.context import get_tenant_id
    tid = get_tenant_id()
    if tid is not None:
        connection.execute(
            _text(f"SET LOCAL app.current_tenant = {int(tid)}")
        )
```

Verified:

- `tests/security/test_rls_enforced.py` — cross-tenant reads blocked.
- `tests/integration/test_multi_tenant_isolation.py` — Tenant A does
  not see Tenant B's rows across commits.
- `tests/security/test_audit_hash_chain.py` — audit rows written with
  correct `tenant_id` even after intermediate commits.
- `app/tenants/identity/tests/test_login.py` — login succeeds
  without `ObjectDeletedError`.

All Phase 0 tests pass with this listener in place.

---

## Revisit criteria

This decision should be revisited if:

- SQLAlchemy removes the `after_begin` event (unlikely; it's a
  documented public API).
- A future SQLAlchemy version makes `SET LOCAL` redundant by
  supporting per-transaction session variables natively (no sign of
  this).
- We move away from connection pooling (unlikely).
- Performance profiling shows the extra round-trip is measurable at
  scale (would prompt switching to a wrapper or alternative).

None of these is on the horizon. The pattern is stable and widely
used in the SQLAlchemy community.

---

## References

- ADR-0002 — Multi-tenancy via shared DB + RLS
- ADR-0011 — The `roles` table is not RLS-protected
- ADR-0012 — `SET LOCAL app.current_tenant` via interpolated integer
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
  (unrelated; this ADR was previously numbered 0013)
- ADR-0015 — Signup lifecycle (references this ADR for out-of-request
  provisioning)
- `docs/07_multi_tenancy.md` — §3.1 (how the tenant context is set)
- `docs/14_runbook.md` — §6 (RLS context — where it's set)
- `docs/19_implementation_document.md` — §10 (multi-tenancy as-built)
- `app/__init__.py` — the listener implementation
- `app/extensions.py` — extension registration order
- SQLAlchemy docs: `SessionEvents.after_begin`