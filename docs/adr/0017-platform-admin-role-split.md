# ADR-0017: Platform Admin Role Split and Platform Staff Accounts

- **Status:** Accepted, implemented in Phase 1 Part 4
- **Date:** Phase 1 Part 4
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB + RLS)
  - ADR-0011 (`roles` is not RLS-protected)
  - ADR-0013 (`plans` and `plan_features` are not RLS-protected)
  - ADR-0016 (`after_begin` listener re-applies RLS context)

---

## Context

In Phase 0 and the first three parts of Phase 1, `tenant_admin` was the
highest-privilege role in the system. It owned `tenant.*`, and — as a
temporary measure — `plans.read`, `plans.write`, `billing.read`, and
`billing.write`.

That was fine while the platform had no distinct operator UI. But the
SaaS operator (us) and the tenant's own administrator (the customer)
are two different actors:

- The **tenant admin** runs their SACCO or group: they manage users,
  members, savings, loans. They should **not** be able to change the
  platform's plan catalogue, issue invoices to other tenants, suspend
  other tenants, or impersonate other tenants.
- The **platform admin** runs the SaaS: they manage tenants, plans,
  billing, and platform staff. They should **not** routinely read
  tenant data — only when supporting a specific, logged case.

Keeping these two roles separate is required for:

1. **Security** — a compromised tenant admin account must not be able
   to damage the platform or other tenants.
2. **Audit** — the audit log must clearly show platform actions as
   distinct from tenant actions.
3. **UX** — the platform admin sees a different UI (tenant list,
   metrics, billing) than the tenant admin (their SACCO's dashboard).

Two design questions had to be settled:

- **Q1:** What permissions move from `tenant_admin` to `platform_admin`?
- **Q2:** Where do platform staff accounts live — in the existing
  `users` table, or a separate `platform_users` table?

---

## Decision

### D1 — Introduce a `platform_admin` role

A new **system role**, `platform_admin`, is added to the roles
catalogue. It holds:

- `platform.admin` — full access to the platform admin console
- `platform.tenants.read` — list and view tenants
- `platform.tenants.write` — suspend, exit, change plan
- `platform.users.read` — list platform staff
- `platform.users.write` — create/edit/disable platform staff
- `platform.impersonate` — start an impersonation session
- `plans.read` / `plans.write` (moved from `tenant_admin`)
- `billing.read` / `billing.write` (moved from `tenant_admin`)
- `*.read` — read-only access to tenant data, for support

The role is seeded by migration `0010_platform_admin`.

### D2 — `tenant_admin` loses `plans.write` and `billing.write`

After Part 4:

| Permission | Before | After |
|---|---|---|
| `plans.read` | `tenant_admin` | `platform_admin` |
| `plans.write` | `tenant_admin` | `platform_admin` |
| `billing.read` | `tenant_admin` | `platform_admin` |
| `billing.write` | `tenant_admin` | `platform_admin` |

`tenant_admin` retains `tenant.*` (manage own tenant), plus
`user.*`, `branches.*`, `audit.read`, `audit.verify`,
`features.read`, `features.write`.

The tenant-facing "which plan are we on?" page is a read-only view
served by a new endpoint on the tenant admin dashboard, not a
`plans.read` link into the platform UI.

### D3 — Platform staff live in `users` with `tenant_id = NULL`

Platform staff accounts are stored in the existing `users` table, with
`tenant_id = NULL` and `role = 'platform_admin'`.

Concretely:

- `users.tenant_id` becomes **nullable**. Migration `0010` alters the
  column.
- The `users` RLS policy becomes **permissive**: rows with
  `tenant_id IS NULL` (platform staff) are visible only in
  platform-staff contexts; rows with `tenant_id = X` are visible in
  tenant X's context. The `WITH CHECK` clause similarly allows both.
- `platform_admin` users have `role.name = 'platform_admin'`.
- The login flow is unchanged: the same `users` table, the same
  Argon2id, the same TOTP, the same session management.
- The auth resolver distinguishes them by `role.name`; the UI and
  route decorators branch on it.

**Why not a separate `platform_users` table:**

- It duplicates login, session, 2FA, and password reset logic.
- It needs a parallel session store, or a discriminated session.
- Two auth flows double the attack surface and the code to maintain.
- The `audit_log` permissive-policy pattern (ADR-0002 §4) already
  proves that "tenant_id nullable + permissive RLS" works.

**Why not just give the platform team a special tenant:**

- That would make "the platform" look like a tenant, which pollutes
  the tenant list, the billing flow, and the resolver.
- The `tenant_id = NULL` row is honest: this account is not
  associated with any tenant.

### D4 — Platform staff cannot be created by tenants

Only an existing `platform_admin` can create another `platform_admin`.
The route `/platform/admin/users/new` is guarded by
`@require_permission("platform.users.write")`, which only
`platform_admin` holds.

The first `platform_admin` is seeded by `flask seed-platform`
(or by migration `0010` in a fresh environment).

### D5 — Impersonation is consent-based and audited

Impersonation is the one place where a platform admin temporarily
becomes a tenant. It is heavily constrained:

1. Requires an explicit **reason** entered by the admin.
2. Requires the **tenant admin's consent** — the tenant admin sees an
   "allow support access" toggle in their profile; without it,
   impersonation is refused.
3. Starts a **distinct session** — the impersonation cookie is separate
   from the platform admin's own session; the two never coexist in one
   cookie.
4. Every request during impersonation is written to the audit log with
   `impersonated_by = <platform_admin_id>`.
5. The UI shows a persistent yellow banner: "Impersonating {tenant}.
   Click here to exit."
6. **Cannot** be used to change roles, grant permissions, or elevate
   to `platform_admin`.
7. Terminates on logout, on idle timeout (30 minutes, shorter than the
   normal 8-hour window), or when the admin clicks "exit".

Implementation lives in `app/platform/admin/services/impersonation_service.py`
and `app/platform/admin/routes.py`.

### D6 — The console is a separate blueprint

All platform-admin routes live in `app/platform/admin/`, mounted at
`/platform/admin/`. This module:

- Owns `impersonation_sessions` (new table).
- Does **not** own `tenants`, `plans`, `billing`, or `users` — it
  reads them via their services, and routes that mutate them are
  guarded by the corresponding `platform.*` permission.
- Is registered with `url_prefix="/platform/admin"`.

---

## Consequences

### Positive

- **Clear separation of concerns.** Tenant admins cannot damage the
  platform; platform admins cannot casually read tenant data.
- **Audit clarity.** Every platform action is logged with the actor's
  `platform_admin` role and — for impersonation — the reason.
- **Small attack surface.** Platform staff reuse the same auth stack;
  no parallel identity system.
- **Easy migration.** `users.tenant_id` becomes nullable; existing
  tenant users are unaffected. The RLS policy is extended, not
  replaced.
- **Consistent with existing patterns.** The `tenant_id IS NULL` +
  permissive RLS approach mirrors `audit_log` (ADR-0002 §4, ADR-0011).

### Negative

- **One table, two kinds of users.** `users` now holds both tenant
  staff and platform staff. Every query touching `users` must be
  aware that `tenant_id` can be `NULL`. Mitigations:
  - The service layer (`auth_service`, `role_service`) always checks
    the user's role, not just the tenant_id.
  - The login resolver treats `tenant_id IS NULL` + `platform_admin`
    as "route to `/platform/admin/`".
  - Tests cover the case explicitly
    (`test_platform_admin_login_lands_on_console`).
- **RLS policy for `users` becomes more complex.** The permissive
  policy has to allow:
  - `tenant_id = current_tenant` for tenant staff, AND
  - `tenant_id IS NULL` when the requesting context is a platform
    admin.
  Mitigation: the existing `audit_log` policy is the template; it uses
  `tenant_id IS NULL OR tenant_id = current_setting(...)`. The
  `users` policy will be the same shape.

  **Note:** this does **not** mean every tenant can see every
  platform user. It means the DB policy allows the row; the route
  layer (`@require_permission`) enforces that only a platform admin
  can request it. The two layers together give the correct
  behaviour. This matches the pattern established for `audit_log`.

- **Impersonation is powerful.** Mitigations listed in D5. In
  particular, the tenant-admin consent flag is what prevents a rogue
  platform employee from reading arbitrary tenants' data at will —
  they would need to ask the tenant to enable it.

### Neutral

- The `platform_admin` role is added to the system roles catalogue.
  Tenants see it in the roles table (as a `tenant_id = NULL` row) but
  cannot assign it — the `role_service.assignable_roles()` method
  excludes it.
- The seed for the first platform admin is part of `flask seed-platform`,
  unchanged in shape.

---

## Alternatives considered and rejected

### A. Keep using `tenant_admin` with a "super" flag

Rejected. A flag on a role is exactly the kind of conditional that
breeds bugs ("is this admin super today?"). Two named roles are
unambiguous.

### B. Separate `platform_users` table

Rejected. Duplicates auth. See D3.

### C. Give the platform team its own tenant

Rejected. Pollutes the tenant list and the resolver. See D3.

### D. Impersonation without consent

Rejected. For a financial system, a support employee being able to
read any tenant's data without an explicit grant is a compliance
liability under DPA 2019 (purpose limitation). The consent flag is
the minimum viable control. It can be relaxed in a specific
emergency-access scenario (Phase 9), but only with an additional ADR.

### E. Platform admin as a Postgres superuser

Rejected outright. The app never connects as `postgres`. Platform
admins use the same `sacco` role, governed by the same RLS.

---

## Implementation snapshot

| File | Change |
|---|---|
| `app/core/security/rbac.py` | Add `platform_admin` role and `platform.*` permissions; move `plans.*` and `billing.*` off `tenant_admin` |
| `app/platform/admin/` | New blueprint (routes, services, templates, tests) |
| `migrations/versions/0010_platform_admin.py` | `users.tenant_id` nullable; permissive RLS on `users`; new `impersonation_sessions` table; seed `platform_admin` role |
| `app/conftest.py` | `impersonation_sessions` added to `TENANT_TABLES` if tenant-scoped (it is not — see below); the `users` RLS change is tested separately |
| `app/platform/admin/tests/` | New tests |

The `impersonation_sessions` table has both `platform_admin_id`
(NULL tenant) and `tenant_id` (the impersonated tenant). It is
**platform-scoped**: no RLS, but every write is audited. The audit
trail is what makes it safe; RLS is not applicable because the row is
meaningfully about two different tenants at once.

---

## Revisit criteria

- **Consent-based impersonation becomes a bottleneck** for support
  (e.g., tenants always have it off). Revisit in Phase 9 with a
  break-glass flow: time-limited elevated access with a mandatory
  post-hoc notification to the tenant. Requires a new ADR.
- **Platform staff count grows beyond ~20.** Consider a finer-grained
  permission model (`platform.billing.write` distinct from
  `platform.tenants.write`). At 2–5 staff, the current split is
  sufficient.
- **A regulator requires platform actions to be co-signed.** Add a
  maker-checker to `platform.tenants.write`. Requires a new ADR.

---

## References

- ADR-0002 — Multi-tenancy via shared DB + RLS
- ADR-0011 — `roles` is not RLS-protected
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
- ADR-0016 — `after_begin` listener re-applies RLS context
- `docs/08_security.md` §4.5 (impersonation rules)
- `docs/19_implementation_document.md` §16 (Phase 1 scope)
- `docs/21_development_phases.md` (Phase 1 Part 4)
- `docs/23_handoff.md` §7 (Part 4 deliverables)
- Uganda Data Protection and Privacy Act, 2019 — purpose limitation