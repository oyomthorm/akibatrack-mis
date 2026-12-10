# Platform — Admin

The SaaS operator console. Manages tenants, platform staff, and
consent-based impersonation.

Introduced in **Phase 1 Part 4**. See ADR-0017 (role split) and
ADR-0018 (RLS context) for the underlying decisions.

---

## Purpose

This module is where **we** (the platform operator) run the SaaS. It
is distinct from anything a tenant sees. Every route here requires
the `platform_admin` role; no other role can access it.

What it does:

1. **Tenant lifecycle.** List, view, suspend, exit, and change plan.
2. **Platform staff.** Create, edit, deactivate other `platform_admin`
   accounts.
3. **Support impersonation.** Start a consent-based, time-limited,
   fully-audited session where a platform admin acts as a tenant user.

What it does **not** do:

- Read or modify tenant data outside the impersonation flow.
- Manage tenant users (that's the tenant's job).
- Modify the plans catalogue (that's `app/platform/plans/`).
- Issue invoices (that's `app/platform/billing/`).

---

## RLS context

The console runs with:

- `app.is_platform_admin = 'true'`
- `app.current_tenant` unset

This lets it read and write across every tenant's data. The flag is
set by `app.before_request` **only** when the authenticated user's role
is `platform_admin`. See ADR-0018.

Impersonation is the one exception: while impersonating, the platform-
admin flag is cleared and `app.current_tenant` is set to the target
tenant. The impersonated session sees exactly what the tenant's own
users see.

---

## Models

Defined in `models.py`. Currently one model.

### `ImpersonationSession`

One row per impersonation attempt.

| Field | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `platform_admin_id` | `BIGINT FK` | → `users.id` |
| `tenant_id` | `BIGINT FK` | → `tenants.id` |
| `reason` | `TEXT` | Required; shown to the tenant on request |
| `ip` | `VARCHAR(45)` | |
| `user_agent` | `VARCHAR(255)` | |
| `started_at` | `TIMESTAMPTZ` | |
| `last_seen_at` | `TIMESTAMPTZ` | Refreshed on every `current()` call |
| `ended_at` | `TIMESTAMPTZ` | NULL while active |
| `ended_reason` | `VARCHAR(40)` | `manual` / `idle_timeout` / `logout` / `admin_disabled` / `tenant_inactive` |

**RLS:** disabled. The table is platform-scoped; only platform admins
read it, and only via the console.

**Check constraints:**

- `ended_at IS NULL OR ended_reason IS NOT NULL`
- `ended_reason IS NULL OR ended_reason IN (...)`

**Audited:** yes (in `AUDITED_TABLES`).

---

## Services

### `admin_service`

Tenant list, metrics, and lifecycle.

| Function | Purpose |
|---|---|
| `platform_metrics()` | Total tenants, status breakdown, MRR, new signups (30d) |
| `list_tenants(status=, edition=, plan_code=, q=)` | Filtered list with plan + user count |
| `get_tenant_detail(tenant_id)` | Tenant + subscription + user count |
| `suspend_tenant(tenant_id, reason, actor)` | Set `status='suspended'`, emit signal |
| `activate_tenant(tenant_id, actor)` | Set `status='active'`, emit signal |
| `exit_tenant(tenant_id, reason, actor)` | Set `status='exited'`, emit signal |
| `change_tenant_plan(tenant_id, plan_code, note, actor)` | Delegate to `SubscriptionService.subscribe` |

Exceptions: `AdminServiceError` with a stable `code`.

### `impersonation_service`

Consent-based impersonation with full audit trail.

| Function | Purpose |
|---|---|
| `tenant_consented(tenant)` | Read `TenantConfig.settings["support_access_enabled"]` |
| `can_impersonate(admin, tenant)` | Return `(allowed, reason)` |
| `start(admin, tenant, reason, ip, ua)` | Create session row, set Flask session, swap context |
| `current()` | Active session, or `None`. Enforces the 30-minute idle timeout. **Does not commit.** |
| `is_impersonating()` | Shorthand for `current() is not None` |
| `stop(reason="manual")` | End the session. Idempotent. |
| `require_no_impersonation()` | Abort 403 if currently impersonating |

Exceptions: `ImpersonationError` with a stable `code`.

**Rules enforced in `can_impersonate`:**

1. Actor's role must be `platform_admin`.
2. Tenant status must not be `suspended` or `exited`.
3. Tenant must have enabled support access.
4. No impersonation session may already be active.

### `platform_user_service`

CRUD for platform staff accounts.

| Function | Purpose |
|---|---|
| `list_staff(active_only=False)` | All `platform_admin` users |
| `get(user_id)` | Fetch by id (raises on missing / non-admin) |
| `create(...)` | New staff account; hashes password; checks uniqueness |
| `update(user_id, ...)` | Edit name, email, active; optional password change |
| `deactivate(user_id, actor)` | Soft-disable; refuses last-admin and self |
| `reactivate(user_id)` | Re-enable |

Exceptions: `PlatformUserError` with a stable `code`.

**Critical rule:** you cannot deactivate the last active platform
admin. Without this guard, a single click could lock every staff
member out of the console.

---

## Routes

Prefix: `/platform/admin`.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/` | `platform.admin` | Landing page with metrics |
| `GET` | `/tenants/` | `platform.tenants.read` | Tenant list with filters |
| `GET` | `/tenants/<id>` | `platform.tenants.read` | Tenant detail |
| `GET/POST` | `/tenants/<id>/suspend` | `platform.tenants.write` | Suspend (reason required) |
| `GET/POST` | `/tenants/<id>/exit` | `platform.tenants.write` | Exit (reason + confirm) |
| `GET/POST` | `/tenants/<id>/plan` | `platform.tenants.write` | Change plan |
| `GET/POST` | `/impersonate/<tenant_id>` | `platform.impersonate` | Start impersonation |
| `GET/POST` | `/impersonate/exit` | `platform.impersonate` | End impersonation |
| `GET` | `/users/` | `platform.users.read` | Platform staff list |
| `GET/POST` | `/users/new` | `platform.users.write` | Create staff account |
| `GET/POST` | `/users/<id>/edit` | `platform.users.write` | Edit staff account |
| `POST` | `/users/<id>/deactivate` | `platform.users.write` | Deactivate |
| `POST` | `/users/<id>/reactivate` | `platform.users.write` | Reactivate |

Every route:

- Requires login (`@login_required`).
- Requires the listed permission (`@require_permission(...)`).
- Is exempt from the tenant check in `app.before_request`
  (`is_platform_route = endpoint.startswith("platform_admin.")`).

Routes that mutate platform-wide state (staff CRUD, tenant
suspend/exit, plan change) call
`ImpersonationService.require_no_impersonation()` first. An
impersonated session must not be able to change platform data.

---

## Templates

`templates/admin/`:

- `_nav.html` — shared sub-navigation
- `home.html` — metrics landing
- `tenants/list.html` — filterable table
- `tenants/detail.html` — one tenant with actions
- `tenants/suspend.html` — form
- `tenants/exit.html` — form with confirm checkbox
- `tenants/plan_change.html` — plan select
- `impersonate/start.html` — consent-gated form
- `impersonate/no_consent.html` — refusal page
- `users/list.html` — staff table
- `users/form.html` — create/edit form

The yellow "Impersonating X" banner is rendered by
`layouts/base.html` (both tenant-side and admin-side). Its data comes
from the `impersonation_banner` Jinja global registered in
`app/__init__.py`.

---

## Permissions

Declared in `permissions.py`:

- `platform.admin`
- `platform.tenants.read` / `platform.tenants.write`
- `platform.users.read` / `platform.users.write`
- `platform.impersonate`

Granted to the `platform_admin` role in
`app/core/security/rbac.py`. No other role has them.

**Note:** in Phase 1 Part 4, `plans.read` / `plans.write` and
`billing.read` / `billing.write` moved off `tenant_admin` and onto
`platform_admin`.

---

## Migration

`migrations/versions/0010_platform_admin.py`:

- `users.tenant_id` → nullable
- `user_sessions.tenant_id` → nullable
- `users` RLS policy → permissive (allow `tenant_id IS NULL`)
- `user_sessions` RLS policy → permissive
- `impersonation_sessions` table + indexes + check constraints
- Seed the `platform_admin` role

Reversible. The downgrade refuses if any `users` row has
`tenant_id = NULL`.

---

## Tests

`tests/integration/test_platform_admin.py` — 18 tests.

Covers:

- Access control (unauthenticated, tenant-admin blocked)
- Tenant list, filters, detail
- Suspend (with audit check)
- Exit
- Plan change
- Impersonation: consent check, session row, exit
- Platform staff: list, create, last-admin guard

**Known test-harness issues (Phase 1 Part 4):** 4 tests are marked
`xfail` pending a test-harness refactor. The failures are test-
infrastructure, not code bugs. See `docs/23_handoff.md` §"Test
harness".

Also see `tests/security/test_rls_platform_admin.py` — 12 tests
verifying the RLS policy shape the migration introduced.

---

## Events

**Published:** none directly. The service functions emit the existing
`tenant.suspended`, `tenant.activated`, `tenant.exited` signals
(declared in `app/signals.py`).

**Subscribed:** none.

---

## Dependencies

Depends on:

- `app.core.tenancy.context` — `set_tenant`, `set_platform_admin`,
  `clear_*`
- `app.core.security.rbac` — `require_permission`
- `app.core.models.base` — `TenantMixin` (used indirectly)
- `app.platform.plans` — `PlanService`, `SubscriptionService`
- `app.platform.tenants` — `Tenant`, `TenantConfig`
- `app.tenants.identity` — `User`, `Role`
- `app.extensions.db`
- `app.signals` — tenant lifecycle signals

Does **not** depend on `app.tenants.savings`, `loans`, etc. — those
belong to later phases.

---

## Non-obvious behaviour

- **`start()` swaps the Flask session.** After `start()`, the
  `impersonation_session_id` is stored in the Flask session and the
  contextvars are switched. The caller (a route) redirects to the
  tenant's dashboard.
- **`current()` does not commit.** It uses `flush()` inside a
  try/except. Committing inside a getter breaks callers with open
  transactions. See `docs/07_multi_tenancy.md` §7 for the general
  pattern.
- **Idle timeout is enforced on every access.** There is no
  background job. If a session has been idle for over 30 minutes, the
  next call to `current()` marks it ended and returns `None`.
- **The last-admin guard is authoritative.** `deactivate()` refuses
  if `count_active(exclude_id=user.id) == 0`.
- **Impersonation blocks privileged actions.** Any route that
  mutates platform-wide state calls `require_no_impersonation()`.
  This is deliberate — an impersonator is a tenant user; they must
  not modify platform data.

---

## References

- ADR-0017 — Platform admin role split
- ADR-0018 — Platform admin RLS context
- `docs/07_multi_tenancy.md` §2.3 and §7.13
- `docs/08_security.md` §4.5 — impersonation rules
- `docs/19_implementation_document.md` §Part III, Phase 1 Part 4
- `docs/21_development_phases.md` — Phase 1 Part 4
- `app/platform/tenants/README.md` — tenant lifecycle
- `app/platform/plans/README.md` — plan catalogue