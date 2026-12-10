# ADR-0018: Platform Admin RLS Context

- **Status:** Accepted, implemented in Phase 1 Part 4
- **Date:** Phase 1 Part 4
- **Deciders:** Architect, Tech Lead, Security Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0011 (`roles` is not RLS-protected)
  - ADR-0013 (`plans` and `plan_features` are not RLS-protected)
  - ADR-0016 (`after_begin` listener re-applies RLS context)
  - ADR-0017 (platform admin role split)

---

## Context

The platform admin console (Phase 1 Part 4, per ADR-0017) needs to
read tenant-scoped tables — `users`, `subscriptions`, `invoices`, and
later `members`, `savings_accounts`, `loans` — to give platform staff
the context they need to answer support tickets.

But the RLS policy on every tenant-scoped table is strict:

    USING (tenant_id = current_setting('app.current_tenant', true)::bigint)

Under that policy, a platform admin sees zero rows for any tenant
unless they impersonate that tenant. That defeats the purpose of the
console: platform staff need to see tenant data to help tenants, and
they need to do it without becoming the tenant.

There is a second problem specific to the platform admin's own
account. `users.tenant_id` is `NULL` for platform staff (ADR-0017
section D3). The `users` policy is permissive on `NULL`, so a
platform admin can read their own row when the tenant context is
empty. But the moment any tenant context is set — because the
platform admin is looking at a tenant list, or has just loaded a
tenant — the platform admin's own `users` row falls outside the
policy's `tenant_id = current_tenant` branch and disappears.

So the platform admin console needs a mode in which the RLS policies
grant cross-tenant read access, without weakening tenant isolation
for anybody else.

### Alternatives considered

1. **Platform staff impersonate every tenant they look at.**
   Impersonation (ADR-0017 section D5) is a heavy-weight operation:
   it requires tenant consent, creates an audited session, and
   changes the effective user. Using it for routine reads would
   generate a mountain of audit noise and would break the platform
   admin console's ability to show cross-tenant dashboards.

2. **Give the app's DB role `BYPASSRLS`.**
   This defeats the entire isolation model (ADR-0002). Rejected.

3. **Add a per-table exception for platform-scoped rows.**
   This does not solve the problem. The problem is not that
   platform-scoped rows need to be visible; it is that tenant-scoped
   rows need to be visible to a specific class of user under
   specific conditions.

4. **Use a second DB role for the platform admin console.**
   Requires a second connection pool, a second set of migrations,
   and a way to route requests to one role or the other. Complex,
   error-prone, and the routing decision is exactly the same as the
   one we can encode in a session variable.

The problem is narrow: **make RLS policies grant cross-tenant
visibility when, and only when, the request belongs to a platform
admin**.

---

## Decision

Add a **second session variable**, `app.is_platform_admin`, and a
second branch to every RLS policy:

    USING (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        [ OR tenant_id IS NULL ]   -- only for permissive tables
    )

When `app.is_platform_admin = 'true'`, all rows are visible. When it
is `'false'` (the default), the strict tenant filter applies.

The variable is set per request in `app.before_request`:

    # 1. Clear the flag first. Fail closed.
    set_platform_admin(False)

    # 2. Resolve the tenant as usual.
    resolve_tenant()

    # 3. Set the flag if the authenticated user is a platform admin.
    if current_user.is_authenticated:
        if current_user.role and current_user.role.name == "platform_admin":
            set_platform_admin(True)

The contextvar feeds the same `before_cursor_execute` listener that
already sets `app.current_tenant` (ADR-0016, `docs/07_multi_tenancy.md`
section 3.2). The listener issues both `SET LOCAL` statements before
every statement, on the exact connection the statement will use.

`SET LOCAL` (not `SET`) is deliberate: it is transaction-scoped, so
the flag clears at the end of the transaction. A pooled connection
cannot carry the flag into the next request.

### Consent-based impersonation is a separate concern

Impersonation is not the same as the platform-admin context. When a
platform admin is browsing the console, they run with
`app.is_platform_admin = 'true'` and no tenant context. When a
platform admin impersonates a tenant (ADR-0017 section D5), the
session becomes the tenant's session: `app.current_tenant` is set to
that tenant, `app.is_platform_admin` is `'false'`, and everything the
admin does is audited as an impersonated action. The two modes do not
overlap.

`ImpersonationService.is_impersonating()` checks the session, not the
contextvar. A request either runs in the platform-admin context or in
an impersonation session, never both.

### Why not a boolean on the user?

`app.is_platform_admin` is a session variable, not a claim baked into
a JWT or a user record. This matters for two reasons:

1. **Revocation.** If a platform admin's account is disabled
   mid-session, the next request will not set the flag.
2. **Consistency with `app.current_tenant`.** The two variables are
   set at the same time, by the same mechanism, and cleared by the
   same mechanism (transaction end). Keeping them in the same layer
   makes the reasoning simpler.

---

## Consequences

### Positive

- **The platform admin console works.** A platform admin can read
  tenant rows, aggregate across tenants, and show tenant detail
  without impersonating.
- **Tenant isolation is unchanged for tenant users.** The policy's
  second branch is evaluated with the same strictness as before.
  Nothing about the tenant-user path changes.
- **The flag is set at exactly one place.** `app.before_request`.
  There is no way to set it from a route, a service, or a template.
- **The flag cannot be set by a tenant user.** It is set only when
  the authenticated user's role is `platform_admin`. Role assignment
  is restricted to platform admins (ADR-0017 section D4).
- **Consistent with the audit model.** Platform-scoped writes go to
  `audit_log` with `tenant_id = NULL`. The audit trail records the
  actor, the reason, and (when applicable) the impersonation session.

### Negative

- **The RLS policy is more complex.** Every policy has two branches
  now. This is a one-time cost per table and is documented in
  `docs/07_multi_tenancy.md` section 2.2.
- **A bug in `before_request` could set the flag incorrectly.** We
  mitigate by clearing the flag first (fail closed) and setting it
  only inside an explicit role check. The check runs on
  `current_user.role.name`, which is loaded by Flask-Login's
  user loader from the DB.
- **Tests must be careful.** A test that leaves the flag set on a
  pooled connection could contaminate the next test. Two mechanisms
  handle this:
  1. `SET LOCAL` is transaction-scoped.
  2. `app/conftest.py`'s `_reset_rls_session_vars` autouse fixture
     issues an explicit reset before every test.
  3. A `PoolEvents.checkout` listener (Phase 1 Part 11) resets the
     session variables on every connection retrieved from the pool.

- **Tenant-scoped queries must run in tenant context.** A route
  that returns tenant data must have `app.current_tenant` set. The
  request hook sets it when the resolver finds a tenant; routes that
  run without a tenant (e.g. the platform admin landing page) must
  not touch tenant-scoped tables without setting the flag.

### Neutral

- **The variable name is symmetric** with `app.current_tenant`. Both
  are session-scoped, both are set in `before_request`, both are
  cleared at transaction end.
- **The audit log records the actor's role.** Platform admin
  actions on tenant data carry `tenant_id = NULL` in `audit_log`,
  and the `user_id` is the platform admin's user id. The row is
  identifiable by role.

---

## Relationship to ADR-0017

ADR-0017 introduced the `platform_admin` role and the split of
platform staff from tenant staff. It specified:

- Platform staff live in `users` with `tenant_id = NULL`.
- Platform admins manage tenants, plans, billing, and staff.
- Impersonation requires tenant consent and is fully audited.

ADR-0017 did not specify **how** the platform admin console would
read tenant-scoped data without impersonating. That is the gap this
ADR closes.

The interaction:

- A platform admin browsing the console runs with
  `app.is_platform_admin = 'true'` (this ADR).
- The console can filter, aggregate, and display tenant rows.
- For support tickets, the platform admin may start a
  consent-based impersonation session (ADR-0017 section D5).
  During impersonation, the flag is `'false'` and the tenant
  context is set to the tenant being impersonated.

---

## Failure modes and mitigations

### FM1: `before_request` fails to clear the flag

**Symptom:** A subsequent tenant request runs with
`app.is_platform_admin = 'true'` and sees cross-tenant data.

**Mitigation:** The first line of `before_request` is
`set_platform_admin(False)`. This is deliberate. Even if the
subsequent `resolve_tenant()` or role check raises, the flag is
already off. Fail-closed ordering is a principle: clear, resolve,
then grant.

### FM2: A role name is spoofed

**Symptom:** A tenant user somehow has `role.name == "platform_admin"`.

**Mitigation:** Role assignment is restricted. `ASSIGNABLE_ROLES` in
`app/core/security/rbac.py` excludes `platform_admin`; the platform
admin console is the only place a platform role can be assigned
(ADR-0017 section D4). The role's `tenant_id` is `NULL`. A tenant
user whose role is `platform_admin` cannot exist unless an
application bug creates it, and no code path does.

### FM3: `SET LOCAL` not applied due to connection reuse

**Symptom:** A query on a pooled connection runs with the previous
request's flag.

**Mitigation:** The `before_cursor_execute` listener on `Engine`
(ADR-0016, `docs/07_multi_tenancy.md` section 3.2) issues
`SET LOCAL app.is_platform_admin = '<flag>'` before every statement,
on the exact connection the statement will use. `SET LOCAL` is
transaction-scoped, so it does not survive the transaction. If the
listener ever fails to fire, the pool-level `PoolEvents.checkout`
listener (Phase 1 Part 11) resets the session variables to the safe
default on every connection retrieved from the pool.

### FM4: A service assumes tenant context but runs without it

**Symptom:** A service call from the platform admin context
silently reads across tenants.

**Mitigation:** Services that need a specific tenant pass
`tenant_id` explicitly when they cannot rely on the contextvar.
For example, `FeatureService.reconcile_with_plan(plan, tenant_id)`
takes a `tenant_id` argument, which the plan-change route supplies
from the URL. Relying on the contextvar alone would be unsafe under
the platform-admin context.

### FM5: Tests contaminate each other

**Symptom:** A test that expects strict tenant isolation sees
another tenant's data because a previous test left the flag set.

**Mitigation:** `app/conftest.py` provides:

- `_reset_tenancy_context` — clears the tenant and platform-admin
  contextvars before and after every test.
- `_reset_rls_session_vars` — issues an explicit `SET LOCAL`
  reset on the current connection.
- `PoolEvents.checkout` listener in `app/core/models/base.py` —
  resets session variables on every connection retrieved from the
  pool.

Tests that specifically exercise the platform-admin context use
`use_platform_admin()` (from `app/conftest.py`) or the
`_platform_admin_context(app)` helper, both of which clean up after
themselves.

---

## Implementation snapshot

| File | Role |
|---|---|
| `app/core/tenancy/context.py` | `set_platform_admin`, `clear_platform_admin`, `is_platform_admin` contextvars |
| `app/core/models/base.py` | `before_cursor_execute` listener issues `SET LOCAL app.is_platform_admin` |
| `app/__init__.py` | `before_request` sets the flag after resolving the tenant |
| `app/core/security/rbac.py` | `platform_admin` role and permissions |
| `migrations/versions/0010_platform_admin.py` | Adds the `is_platform_admin` branch to RLS policies |
| `app/conftest.py` | Test-time RLS reapplication + `use_platform_admin()` helper |
| `tests/security/test_rls_platform_admin.py` | Exercises the flag's effect on RLS |
| `tests/integration/test_platform_admin.py` | Exercises the console end to end |

### The RLS policy, in full

For a strict table (e.g. `subscriptions`):

    CREATE POLICY subscriptions_tenant_isolation ON subscriptions
      USING (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
      )
      WITH CHECK (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
      );

For a permissive table (e.g. `users`, `audit_log`, `user_sessions`),
an additional branch:

    OR tenant_id IS NULL

### The listener, in full

In `app/core/models/base.py`:

    @event.listens_for(Engine, "before_cursor_execute", propagate=True)
    def _apply_rls_before_cursor_execute(
        conn, cursor, statement, parameters, context, executemany
    ):
        stripped = statement.lstrip().lower()
        if stripped.startswith("set local"):
            return
        if stripped.startswith(("commit", "rollback", "begin",
                                "savepoint", "release")):
            return

        tid = get_tenant_id()
        flag = "true" if is_platform_admin() else "false"

        try:
            if tid is not None:
                cursor.execute(f"SET LOCAL app.current_tenant = {int(tid)}")
            cursor.execute(f"SET LOCAL app.is_platform_admin = '{flag}'")
        except Exception:
            pass

The check for `set local` in the strip prevents infinite recursion if
some code path itself issues a `SET LOCAL` statement.

### The request hook, in full

In `app/__init__.py`, inside `_install_request_hooks`:

    @app.before_request
    def _before():
        g.request_id = ...

        # 1. Clear the platform-admin flag first. Fails closed.
        set_platform_admin(False)

        # 2. Resolve the tenant for this request.
        resolve_tenant()

        # 3. Tell Postgres which tenant this transaction belongs to.
        if getattr(g, "tenant", None):
            db.session.execute(
                text(f"SET LOCAL app.current_tenant = {int(g.tenant.id)}")
            )

        # 4. Set the platform-admin flag if the authenticated user
        #    is one.
        if current_user.is_authenticated:
            role = getattr(current_user, "role", None)
            if role and role.name == "platform_admin":
                set_platform_admin(True)

---

## Revisit criteria

This decision should be revisited if:

- **A future requirement forces platform staff to see only the
  tenants they are assigned to.** Today, all platform staff are
  equivalent. If the team grows or if a tenant insists on
  "their" platform staff, the flag would need to be scoped to a
  set of tenant ids rather than a boolean. That is a bigger change
  and probably belongs in a new ADR.

- **A DB-level read replica is dedicated to platform analytics.**
  The replica could be configured to connect with a role that has
  a policy granting cross-tenant reads unconditionally, removing
  the need for the session flag on that path. This is a
  performance optimization, not a correctness change.

- **The app connects with a second DB role for the platform
  console.** If the routing could be done by connection rather
  than by session variable, the flag would become redundant. This
  is unlikely to be worth the complexity.

- **A tenant successfully argues that no platform staff should
  ever see their raw rows, only aggregates.** In that case, the
  platform-admin flag would be narrowed to a small number of
  specific tables, and the console would only see aggregates
  elsewhere.

None of these is on the roadmap.

---

## References

- ADR-0002 — Multi-tenancy via shared DB and RLS
- ADR-0011 — `roles` is not RLS-protected
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
- ADR-0016 — `after_begin` listener re-applies RLS context
  (historical; superseded by `before_cursor_execute`)
- ADR-0017 — Platform admin role split and platform staff accounts
- `docs/07_multi_tenancy.md` — RLS design, context setting,
  pitfalls
- `docs/08_security.md` section 4.6 — impersonation rules
- `docs/19_implementation_document.md` section 4.1 — platform admin
  context
- `app/core/models/base.py` — the `before_cursor_execute` listener
- `app/__init__.py` — the `before_request` hook
- `app/core/tenancy/context.py` — the contextvar API
- `migrations/versions/0010_platform_admin.py` — the RLS policy
  change
- `tests/security/test_rls_platform_admin.py`
- `tests/integration/test_platform_admin.py`