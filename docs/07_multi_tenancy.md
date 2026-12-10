# Multi-Tenancy Design

SACCO MIS is a SaaS platform hosting many SACCOs and savings groups on
one deployment. Every tenant's data must be invisible to every other
tenant — even if a query is written incorrectly.

This document describes how tenant isolation is achieved **in the
current codebase**, including the event-listener design that makes the
RLS session context reliable across commits.

**Last updated:** Phase 1 Part 4 (platform admin console).

---

## 1. Model

**Shared database, shared schema.** One Postgres database serves all
tenants. Every tenant-scoped table has a `tenant_id BIGINT` column
referencing `tenants.id`. The column is `NOT NULL` for tenant data
tables; it is nullable on tables that also hold platform-scoped rows
(see §5).

Advantages over per-tenant databases or schemas:

- One schema to migrate; ops stay simple.
- Cheap onboarding (no DB or schema provisioning per tenant).
- Uniform backup, monitoring, and tuning.
- Easy cross-tenant analytics for the platform operator.

The trade-off is that isolation must be enforced rigorously — which is
what this document is about.

---

## 2. Two layers of isolation

Isolation is enforced independently at two levels.

### 2.1 Layer 1 — SQLAlchemy contextvar filter

`app/core/models/base.py` declares `TenantMixin`. Any model that
inherits it participates in the following automation:

- **On write**: a `before_flush` event stamps `tenant_id` from a
  contextvar onto any new object that lacks it.
- **On read**: a `do_orm_execute` event injects
  `WHERE tenant_id = :current` into every SELECT that touches a
  `TenantMixin` subclass.

The contextvar is set by the tenant resolver (see §3) and is cleared at
the end of each request.

If a developer writes `Member.query.all()`, SQLAlchemy rewrites it to:

```sql
SELECT * FROM members WHERE tenant_id = <current>;
```

They cannot accidentally read another tenant's rows through the ORM.

### 2.2 Layer 2 — Postgres Row-Level Security

Every tenant-scoped table has:

```sql
ALTER TABLE <table> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <table> FORCE ROW LEVEL SECURITY;
```

and a policy:

```sql
CREATE POLICY <table>_tenant_isolation ON <table>
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
    [ OR tenant_id IS NULL ]          -- only for NULLABLE_TENANT_TABLES
  )
  WITH CHECK (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
    [ OR tenant_id IS NULL ]          -- only for NULLABLE_TENANT_TABLES
  );
```

`FORCE ROW LEVEL SECURITY` means the policy applies even to the table
owner. The app connects as role `sacco`, which is **not** a superuser
and does **not** have `BYPASSRLS`.

If a query somehow bypasses the SQLAlchemy filter (raw SQL, a
third-party tool, a bug), Postgres still returns zero rows — unless the
platform-admin flag is set (see §2.3).

### 2.3 The platform-admin context (ADR-0018)

The RLS policy has a second branch:

```sql
current_setting('app.is_platform_admin', true) = 'true'
```

When this is `'true'`, all rows are visible. When it is `'false'` (the
default), the strict tenant filter applies.

This lets the platform admin console (Phase 1 Part 4) read and write
tenant data for support. It is **not** a backdoor: the flag can only be
set by `app.before_request`, which sets it when and only when the
authenticated user's role is `platform_admin`.

See ADR-0018 for the full design, alternatives, and failure modes.

### 2.4 Why both layers?

- **SQLAlchemy layer** gives clean errors and good UX during
  development.
- **RLS layer** is the hard, database-enforced safety net.
- Together, they mean a single bug in either layer does not leak data.

---

## 3. How the tenant context is set

### 3.1 Per request

In `app/__init__.py`, `app.before_request` calls `resolve_tenant()`,
which determines the tenant in this priority order:

1. **JWT claim `tenant_id`** (API clients)
2. **`X-Tenant` HTTP header** (API clients that cannot use subdomains)
3. **Subdomain** — `kasese.sacco.ug` → slug `kasese`
4. **Custom domain** — matches `tenant_domains.domain`
5. **Dev-only fallback** — `?__tenant=<slug>` or default `demo`

`resolve_tenant()` calls `set_tenant(t)` on success, or `clear_tenant()`
on failure. The contextvar is now the source of truth for the current
tenant.

`before_request` then optionally sets the platform-admin flag:

```python
set_platform_admin(False)   # clear first — fail closed
if current_user.is_authenticated and current_user.role.name == "platform_admin":
    set_platform_admin(True)
```

### 3.2 How the contextvar reaches Postgres — `before_cursor_execute`

**This is the most important part of the design.**

Two Postgres session variables drive RLS:

- `app.current_tenant` — the tenant id, or unset
- `app.is_platform_admin` — `'true'` or `'false'`

These need to be set on the connection's session at the start of every
transaction, because `SET LOCAL` is transaction-scoped (see ADR-0012)
and every `COMMIT` clears it.

**The listener that sets them lives on `Engine.before_cursor_execute`:**

```python
@event.listens_for(Engine, "before_cursor_execute", propagate=True)
def _apply_rls_before_cursor_execute(
    conn, cursor, statement, parameters, context, executemany
):
    """Issue SET LOCAL for the RLS session variables on this connection."""
    stripped = statement.lstrip().lower()
    if stripped.startswith("set local"):
        return
    if stripped.startswith(("commit", "rollback", "begin",
                            "savepoint", "release")):
        return

    tid = get_tenant_id()
    flag = "true" if _ctx_is_platform_admin() else "false"

    try:
        if tid is not None:
            cursor.execute(f"SET LOCAL app.current_tenant = {int(tid)}")
        cursor.execute(f"SET LOCAL app.is_platform_admin = '{flag}'")
    except Exception:
        pass
```

#### Why `before_cursor_execute` and not `after_begin` / `do_orm_execute`

We tried both, and neither worked reliably:

- **`after_begin`** fires on the connection layer, in a context that
  may not see the Flask request's ContextVars. Symptom: `get_tenant_id()`
  returns `None` in the listener even though the resolver set it.
- **`do_orm_execute`** fires on the ORM layer, in the caller's
  context — but opening `session.connection()` inside the listener
  returns a connection that may differ from the one the pending
  statement will use. Symptom: `SET LOCAL` runs on the wrong
  connection and has no effect on the actual query.

`before_cursor_execute` fires on **the exact connection the statement
is about to run on**, right before the cursor executes. The `SET LOCAL`
and the outer statement run in the same transaction on the same
connection. This is the invariant that makes RLS reliable.

**Do not "simplify" this back to `after_begin` or `do_orm_execute`.**
It looks cleaner and silently doesn't work.

#### Why on every statement, not cached

We tried a `_rls_applied` flag cached in `session.info` to skip the
`SET LOCAL` after the first operation of a transaction. It produced
subtle, timing-dependent failures: the flag drifted from the actual
transaction state whenever a commit happened in a way the cache didn't
observe (e.g. from inside a service like `SubscriptionService.subscribe`).

Issuing `SET LOCAL` before every statement is idempotent, costs under
1 ms per statement, and eliminates the whole class of bugs.

### 3.3 Outside requests

Any code path that runs outside the request cycle must set the
contextvar itself.

**Provisioning** (`app/core/tenancy/provisioning.py`):

```python
set_tenant(tenant)
```

The `before_cursor_execute` listener will pick it up on the next
statement. No manual `SET LOCAL` is required — but if you're making raw
SQL calls outside the ORM, set `SET LOCAL` explicitly:

```python
connection.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
```

**CLI scripts** (`flask seed-demo-tenant`, etc.) set the contextvar
before touching tenant-scoped tables.

**Celery tasks** set the contextvar in `ContextTask.__call__` (see
`app/extensions.py`).

### 3.4 Why `SET LOCAL` and not a bind parameter

Postgres rejects bind parameters in `SET`. See ADR-0012 for the
interpolation pattern — the value is always a Python `int`, never a
user-supplied string.

---

## 4. Contextvars and SQLAlchemy events — the important interaction

The tenancy layer relies on **two mechanisms that don't always see the
same world**:

| Mechanism | Runs where | Sees contextvars? |
|---|---|---|
| `contextvars.ContextVar` | Python execution context | (the source) |
| `Session`, `do_orm_execute` | ORM layer, caller's context | ✅ yes |
| `Session`, `before_flush` | ORM layer, caller's context | ✅ yes |
| `Session`, `after_flush` | ORM layer, caller's context | ✅ yes |
| `Session`, `after_begin` | Connection layer | ⚠️ may see a stale snapshot |
| `Engine`, `before_cursor_execute` | Connection, exact connection for this statement | ✅ yes |
| `Engine`, `connect` / `checkout` | Pool layer | ⚠️ often sees a different context |

**Rule of thumb:** when you need to read a ContextVar, use an event
that fires in the caller's context. For RLS specifically, that means
`before_cursor_execute` on `Engine`, since it fires on the connection
the statement will actually use.

This was the single largest source of bugs during Phase 1 Part 4.

---

## 5. Tables and their RLS status

| Table | RLS | Policy notes |
|---|---|---|
| `tenants` | ❌ | Root table; the resolver must read it before a tenant is known |
| `tenant_configs` | ✅ | Strict |
| `tenant_domains` | ✅ | Strict |
| `tenant_feature_flags` | ✅ | Strict |
| `roles` | ❌ | System catalogue shared by every tenant — see ADR-0011 |
| `branches` | ✅ | Strict |
| `users` | ✅ | Permissive — `tenant_id IS NULL OR tenant_id = current` |
| `user_sessions` | ✅ | Permissive — same as `users` |
| `password_resets` | ✅ | Strict |
| `audit_log` | ❌ | Global chain, not per-tenant; policy dropped in `0024` |
| `gl_accounts` | ✅ | Strict |
| `subscriptions` | ✅ | Strict |
| `invoices` | ✅ | Strict |
| `invoice_lines` | ✅ | Strict |
| `payments` | ✅ | Strict (SaaS invoice payments) |
| `plans` | ❌ | Platform-scoped, shared — see ADR-0013 |
| `plan_features` | ❌ | Platform-scoped, shared — see ADR-0013 |
| `tenant_signups` | ❌ | Platform-scoped staging — see ADR-0015 |
| `impersonation_sessions` | ❌ | Platform-scoped; only platform admins read it |
| `members` | ✅ | Strict (Phase 2) |
| `next_of_kin` | ✅ | Strict (Phase 2) |
| `beneficiaries` | ✅ | Strict (Phase 2) |
| `member_documents` | ✅ | Strict (Phase 2) |
| `journal_entries` | ✅ | Strict (Phase 3) |
| `journal_lines` | ✅ | Strict (Phase 3) |
| `savings_products` | ✅ | Strict (Phase 3) |
| `savings_product_rates` | ✅ | Strict (Phase 3) |
| `savings_accounts` | ✅ | Strict (Phase 3) |
| `savings_transactions` | ✅ | Strict (Phase 3) |
| `share_products` | ✅ | Strict (Phase 3) |
| `share_accounts` | ✅ | Strict (Phase 3) |
| `share_transactions` | ✅ | Strict (Phase 3) |
| `dividend_declarations` | ✅ | Strict (Phase 3) |
| `dividend_allocations` | ✅ | Strict (Phase 3) |
| `cash_sessions` | ✅ | Strict (Phase 3) |
| `cash_movements` | ✅ | Strict (Phase 3) |
| `bank_accounts` | ✅ | Strict (Phase 4 pre-work) |
| `loan_products` | ✅ | Strict (Phase 4) |
| `loan_product_rates` | ✅ | Strict (Phase 4) |
| `loan_product_fees` | ✅ | Strict (Phase 4) |
| `loan_applications` | ✅ | Strict (Phase 4) |
| `loan_guarantors` | ✅ | Strict (Phase 4) |
| `loans` | ✅ | Strict (Phase 4) |
| `loan_schedule` | ✅ | Strict (Phase 4) |
| `loan_transactions` | ✅ | Strict (Phase 4) |
| `loan_provisions` | ✅ | Strict (Phase 4) |
| `bank_statement_imports` | ✅ | Strict (Phase 5 Part 2) |
| `bank_statement_lines` | ✅ | Strict (Phase 5 Part 2) |
| `bank_reconciliations` | ✅ | Strict (Phase 5 Part 2) |
| `journal_adjustments` | ✅ | Strict (Phase 5 Part 3) |
| `accounting_periods` | ✅ | Strict (Phase 5 Part 4) |
| `alembic_version` | ❌ | Alembic internal |

New tenant-scoped tables must:

1. Inherit `TenantMixin` in their model.
2. Have a migration that enables RLS and adds the isolation policy
   **with the `is_platform_admin` branch**.
3. Be added to `TENANT_TABLES` in `app/conftest.py` for the test suite.

**Exception**: system catalogues (like `roles`, `plans`) and
platform-scoped tables (like `tenant_signups`, `impersonation_sessions`)
stay outside RLS and must be documented with an ADR explaining why.

---

## 6. Verifying isolation

### 6.1 As the app user (`sacco`)

Without setting the tenant:

```powershell
psql -U sacco -h localhost -p 5432 -d sacco_dev -c "SELECT COUNT(*) FROM users;"
```

Returns `0` — RLS hides every row.

With the tenant set:

```powershell
psql -U sacco -h localhost -p 5432 -d sacco_dev -c "SET app.current_tenant = 1; SELECT COUNT(*) FROM users;"
```

Returns the count for tenant 1 only.

### 6.2 As the superuser

The `postgres` role bypasses RLS, so it sees the ground truth:

```powershell
psql -U postgres -h localhost -p 5432 -d sacco_dev -c "SELECT COUNT(*) FROM users;"
```

Returns the total across all tenants. **Use this only for admin/debug
tasks.** Application code must never connect as `postgres`.

### 6.3 Automated tests

**Invariant tests** live in `tests/security/test_rls_invariants.py`:

- Contextvar survives multiple transactions.
- `SET LOCAL` is re-applied after every commit.
- RLS still filters after a commit.
- Platform-admin flag survives a commit.
- Contextvar isolation between contexts.

**Behaviour tests** live in:

- `tests/integration/test_multi_tenant_isolation.py` — verifies that the
  SQLAlchemy filter isolates Tenant A from Tenant B.
- `tests/security/test_rls_enforced.py` — verifies that Postgres RLS
  rejects cross-tenant reads at the database level.
- `tests/security/test_rls_platform_admin.py` — verifies the
  platform-admin branch and the NULL-tenant branch.
- `tests/integration/test_platform_admin.py` — verifies the platform
  admin console routes.

The test fixture in `app/conftest.py` reapplies RLS policies after
`db.create_all()` (which does not create them), so these tests run on a
fresh test DB.

### 6.4 Diagnostic one-liner

To confirm the plumbing is healthy:

```powershell
@'
from app import create_app
from app.extensions import db
from app.core.tenancy.context import set_tenant
from sqlalchemy import text

app = create_app("test")
with app.app_context():
    from app.platform.tenants.models import Tenant
    t = Tenant.query.first()
    set_tenant(t)
    db.session.execute(text("SELECT 1"))
    print("before commit:", db.session.execute(
        text("SELECT current_setting('app.current_tenant', true)")
    ).scalar())
    db.session.commit()
    print("after commit: ", db.session.execute(
        text("SELECT current_setting('app.current_tenant', true)")
    ).scalar())
'@ | python -
```

Both lines should print the tenant id. If the second line is empty,
the `before_cursor_execute` listener is not firing — check that it's
registered on `Engine`, not on `Session`, and that `propagate=True` is
set.

---

## 7. Pitfalls (read this before touching the tenancy layer)

Every item below cost significant debugging time during Phase 1 Part 4.
Read them once and remember them.

### 7.1 `after_begin` sees a stale contextvar

**Symptom:** `after_begin` prints `tid=None` even though the resolver
just set the contextvar.

**Cause:** `after_begin` fires at the connection layer, which may run
in a different execution context than the Flask request.

**Fix:** use `before_cursor_execute` on `Engine`. See §3.2.

### 7.2 `session.execute()` inside `do_orm_execute` recurses

**Symptom:** `RecursionError: maximum recursion depth exceeded`, with
thousands of frames through `do_orm_execute`.

**Cause:** `session.execute(...)` runs the SQL through the ORM, which
fires `do_orm_execute` again.

**Fix:** use `session.connection().execute(...)`. Or, prefer the
`Engine.before_cursor_execute` approach (§3.2), which never opens a
connection itself.

### 7.3 Reading an expired attribute after a commit

**Symptom:** `ObjectDeletedError: Instance <X> has been deleted, or
its row is otherwise not present.`

**Cause:** `db.session.commit()` expires every attribute on every
instance. The next attribute read triggers a refresh SELECT. If the
refresh runs without the correct RLS context, the SELECT returns zero
rows and SQLAlchemy raises `ObjectDeletedError`.

**Fix:** read all needed attributes **before** the commit and cache
the values. See `AuthService.authenticate` for the pattern.

### 7.4 Setting an expired attribute also raises

**Symptom:** same `ObjectDeletedError`, but the traceback is in
`attributes.py:__set__`.

**Cause:** SQLAlchemy's attribute setter reads the old value to detect
changes. If the attribute is expired and the refresh fails, the setter
raises too.

**Fix:** `db.session.expire_all()` before the read, or avoid touching
the instance at all — cache the value and pass it separately.

### 7.5 Event listeners on `Session` need `propagate=True`

**Symptom:** listeners registered on `sqlalchemy.orm.Session` don't
fire.

**Cause:** Flask-SQLAlchemy uses a subclass of `Session`. Without
`propagate=True`, the listener only fires for the exact base class.

**Fix:** add `propagate=True` to every `event.listens_for(Session, ...)`
and `event.listens_for(Engine, ...)`.

### 7.6 `scoped_session` is a proxy

`db.session` is a `scoped_session`, not a `Session`. Registering a
listener on `db.session` unwraps to the underlying class. Registering
on `Session` directly requires `propagate=True` to reach subclasses.
Both approaches work; be consistent.

### 7.7 Audit listener needs `before_flush`

**Symptom:** audit rows are never written, but the audit test passes.

**Cause:** the audit listener reads `session.new` / `session.dirty` /
`session.deleted` in `after_flush` — but those collections are
**empty** by then. They're populated in `before_flush` and cleared
once the flush completes.

**Fix:** capture in `before_flush`, write in `after_flush`. See
`app/core/security/audit.py` and the audit README.

### 7.8 Test fixtures must clean the contextvars

**Symptom:** a test that ran a query under tenant A sees tenant A's
`Tenant` object in the next test — often detached, raising
`DetachedInstanceError`.

**Cause:** contextvars are global to the execution context. Without
clearing, a value set in one test leaks into the next.

**Fix:** an autouse fixture in `app/conftest.py` clears both
contextvars before and after every test. See `_reset_tenancy_context`.

### 7.9 `SET LOCAL` is transaction-scoped

Every `COMMIT` clears it. Any code path that depends on the setting
must either re-issue it or rely on the `before_cursor_execute` listener
to re-issue it. See ADR-0012.

### 7.10 A stale `Tenant` in the contextvar

If `_tenant.get()` returns an ORM instance whose session has closed,
reading `t.id` raises `DetachedInstanceError`. `get_tenant_id()` catches
this and returns `None` — which is the safe fallback, but means the
query runs without a tenant context. Usually that's correct (the
request is anonymous or public); occasionally it masks a bug. Watch for
`get_tenant_id()` returning `None` when you expect a value.

### 7.11 Counting rows without a tenancy context

A test that reads a tenant-scoped table (including `audit_log` for
tenant-scoped events) without first setting the tenancy context will
see zero rows — even if the rows exist. This is RLS working
correctly, but it's easy to mistake for "the writer isn't working."

**Pattern:** any test that asserts on rows in a tenant-scoped table
must either:
- call `set_tenant(t)` and issue `SET LOCAL app.current_tenant = t.id`
  before reading, or
- set the platform-admin flag (via `set_platform_admin(True)` **and**
  `SET LOCAL app.is_platform_admin = 'true'` on the same connection)
  for cross-tenant visibility.

### 7.12 Platform-admin flag also needs `SET LOCAL`

Setting the contextvar (`set_platform_admin(True)`) is not enough.
The Postgres session variable is what the RLS policy reads. If a test
or CLI script sets the flag via `set_platform_admin(True)` but never
triggers an ORM statement, the `before_cursor_execute` listener won't
have fired and the connection will not see the flag.

**Fix:** issue `SET LOCAL app.is_platform_admin = 'true'` explicitly,
or trigger any ORM statement so the listener fires. The platform admin
console does the former via `app.before_request`.

### 7.13 Impersonation and RLS context

While impersonating, the platform admin's connection runs with
`app.current_tenant = <impersonated tenant>` and
`app.is_platform_admin = 'false'`. This means the impersonated session
sees exactly what the tenant's own users see — no more, no less. This
is by design (ADR-0017 §D5): every action during impersonation is
audited, and the tenant sees the audit trail.

If a new feature needs to read across tenants while impersonating, it
must not — the impersonated session has no cross-tenant visibility.
The platform admin must exit impersonation first.

---

## 8. Future evolution

Two paths remain open if the current model hits limits:

### 8.1 Per-tenant database sharding

For very large tenants, we can move their data to a dedicated Postgres
database. Application code stays the same; the connection string is
chosen per tenant via a routing layer. This is a Phase 3+ concern.

### 8.2 Custom tenant roles

Phase 2 will introduce **custom roles** per tenant. These will live in a
new `tenant_roles` table with strict RLS (unlike the shared `roles`
catalogue), so tenants can define their own permission sets without
affecting others.

---

## 9. References

- ADR 0002 — Multi-tenancy via shared DB + RLS
- ADR 0011 — The `roles` table is not RLS-protected
- ADR 0012 — `SET LOCAL app.current_tenant` via interpolated integer
- ADR 0013 — `plans` and `plan_features` are not RLS-protected
- ADR 0015 — Signup lifecycle and `tenant_signups` ownership
- ADR 0016 — `after_begin` listener re-applies RLS context
  *(historical; superseded by `before_cursor_execute` — see §3.2)*
- ADR 0017 — Platform admin role split
- ADR 0018 — Platform admin RLS context
- `app/core/models/base.py` — TenantMixin, tenant filter, RLS listener
- `app/core/tenancy/context.py` — contextvars
- `app/core/tenancy/resolver.py` — request-time resolution
- `app/core/tenancy/provisioning.py` — tenant bootstrap
- `app/__init__.py` — `before_request` hook
- `app/conftest.py` — test-time RLS reapplication + contextvar hygiene
- `migrations/versions/0002_rls_policies.py` — initial RLS setup
- `migrations/versions/0005_roles_no_rls.py` — roles exception
- `migrations/versions/0010_platform_admin.py` — nullable tenant_id,
  RLS relaxation, `impersonation_sessions`
- `tests/security/test_rls_invariants.py` — invariant tests
- `tests/security/test_rls_enforced.py` — behaviour tests
- `tests/security/test_rls_platform_admin.py` — platform-admin policy