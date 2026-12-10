# Platform — Tenants

Tenant lifecycle management for the SaaS platform. This module owns
the `Tenant` model — the root of every tenant-scoped row in the
database — plus its configuration, domains, feature flags, and
branches.

It also owns the public signup flow (email-based verification →
provisioning) and the shared `SignupService` used by both signup
paths.

---

## Scope

**In scope**

- Tenant records: creation, view, suspend, exit
- Per-tenant configuration (`TenantConfig`)
- Custom domains (`TenantDomain`)
- Per-tenant feature flags (`TenantFeatureFlag`)
- Branches (`Branch`) — CRUD UI arrives in Phase 1 Part 9
- Public signup flow:
  - Quick path (immediate provisioning)
  - Wizard path (staged + email verification)
- `SignupService`: slug validation, password hashing, provisioning
  delegation, subscription attachment, signal emission
- Lifecycle signals: `tenant.provisioned`, `tenant.suspended`,
  `tenant.activated`, `tenant.exited`

**Out of scope**

- Subscription plans and billing (see `app/platform/plans` and
  `app/platform/billing`)
- Per-tenant user management (see `app/tenants/identity`)
- The public signup wizard UI (see `app/tenants/onboarding`)
- Platform admin console actions on tenants (see `app/platform/admin`)

---

## Models

All models in `models.py`.

### `Tenant`

The root of the schema. One row per SACCO or Group using the platform.
No `tenant_id` column — it *is* the tenant.

| Column | Type | Notes |
|---|---|---|
| `id` | BigInteger PK | |
| `slug` | String(40) unique | Subdomain identifier |
| `name` | String(120) | Display name |
| `legal_name` | String(200) | Registered name |
| `umra_license_no` | String(60) | UMRA license |
| `tin` | String(20) | Taxpayer ID |
| `edition` | String(20) | `sacco` / `group` / `hybrid` |
| `plan` | String(20) | `free` / `standard` / `premium` / `enterprise` |
| `status` | String(20) | `trial` / `active` / `suspended` / `exited` |
| `primary_domain` | String(120) unique | Optional custom domain |
| `data_region` | String(20) | Default `af-south-1` |
| `created_at` / `updated_at` | TIMESTAMPTZ | |

Relationships:

- `config` → `TenantConfig` (1:1)
- `domains` → `TenantDomain` (1:N)

RLS: **disabled** — root table, read by the resolver before any
tenant context exists.

**Audited**: yes. `tenants` was added to `AUDITED_TABLES` in
Phase 1 Part 4 because platform admin actions (suspend, exit) must
write an audit trail.

### `TenantConfig`

Per-tenant settings. 1:1 with `Tenant`.

| Column | Type | Default |
|---|---|---|
| `tenant_id` | BigInteger FK unique | |
| `currency` | String(3) | `UGX` |
| `timezone` | String(40) | `Africa/Kampala` |
| `fiscal_year_start_month` | Integer | `1` |
| `default_interest_rate` | Numeric(5,2) | `15` |
| `settings` | JSON | `{}` |

`settings` is a free-form JSON dict. Keys used so far:

- `support_access_enabled` (bool) — tenant admin consent flag for
  platform-admin impersonation (ADR-0017 §D5). Read by
  `ImpersonationService.tenant_consented`. Missing key → not consented.

RLS: **strict**.

### `TenantDomain`

Custom domains per tenant. Verified via DNS TXT record (Phase 11).

| Column | Type | Notes |
|---|---|---|
| `tenant_id` | BigInteger FK | |
| `domain` | String(120) unique | e.g. `mysacco.co.ug` |
| `verified` | Boolean | Default false |

RLS: **strict**.

### `TenantFeatureFlag`

Per-tenant feature toggles.

| Column | Type | Notes |
|---|---|---|
| `tenant_id` | BigInteger FK | |
| `flag` | String(60) | e.g. `momo_enabled` |
| `enabled` | Boolean | Default false |

Unique: `(tenant_id, flag)`.
RLS: **strict**.

### `Branch`

Branch offices of a tenant.

| Column | Type | Notes |
|---|---|---|
| `tenant_id` | BigInteger FK | |
| `code` | String(20) | e.g. `HQ`, `KAS` |
| `name` | String(120) | |
| `address` | String(200) | |
| `phone` | String(20) | |
| `active` | Boolean | Default true |

Unique: `(tenant_id, code)`.
RLS: **strict**.

> **Note:** the `TenantSignup` model was **moved** to
> `app/tenants/onboarding/models.py` in Phase 1 Part 3. It lives with
> the wizard because it's a signup-staging concern, not tenant data.
> This module's services still use it — via an explicit import from
> the onboarding package.

---

## Services

### `TenantService` (`services/tenant_service.py`)

Lifecycle operations on existing tenants. Called by the platform admin
console.

- `suspend(tenant, reason, by)` — sets `status='suspended'`, emits
  `tenant.suspended`
- `activate(tenant, by)` — sets `status='active'`, emits
  `tenant.activated`
- `exit(tenant, reason, by)` — sets `status='exited'`, emits
  `tenant.exited`

**Note:** the platform admin console calls the equivalent functions
in `app.platform.admin.services.admin_service` instead of this
service. That's because the admin console also needs to write audit
rows for `Tenant` (now audited) and coordinate the tenant context.
`TenantService` remains the direct API for programmatic use.

### `ProvisioningService` (`services/provisioning_service.py`)

Thin wrapper over `provision_tenant()` in
`app/core/tenancy/provisioning.py`. Kept as a service so blueprints
have a stable interface.

- `create(...)` — creates tenant, config, roles, GL accounts, admin
  user; RLS-aware

### `SignupService` (`services/signup_service.py`)

Public signup, two paths.

**Quick path (immediate provisioning)**

- `preview_slug(slug)` — availability check + suggestions
- `create_signup(form_data, actor_id)` — provisions a tenant
  immediately

Used by `/platform/tenants/signup` (invite/internal flow).

**Wizard path (staged + verify)**

- `create_pending_signup(form_data, ip, ua)` — records the attempt
  in `tenant_signups`, returns `(signup, plaintext_token)`
- `find_pending_by_token(plaintext_token)` — lookup by token hash
- `verify_and_provision(signup)` — called when the user clicks the
  verification link; provisions the tenant, marks the signup as
  provisioned, applies the pre-hashed password to the admin user,
  attaches the subscription, emits `tenant.provisioned`

Used by `/signup/` (public wizard).

**Support tools**

- `rotate_admin_password(tenant, new_password)` — used by the
  platform admin console (Phase 1 Part 4)

All signup failures raise `SignupServiceError` with a `code` for the
UI to branch on. Common codes:

| Code | Meaning |
|---|---|
| `invalid_slug` | Subdomain doesn't match the pattern |
| `slug_taken` | Another tenant already has it |
| `slug_pending` | A pending signup is in flight for it |
| `missing_name` / `missing_email` | Required fields absent |
| `weak_password` | Password under 8 characters |
| `invalid_edition` | Edition not in `sacco`/`group`/`hybrid` |
| `invalid_plan` | Unknown or inactive plan code |
| `conflict` | IntegrityError during provisioning |
| `provisioning_failed` | ValueError from `provision_tenant` |
| `provisioning_crashed` | Unexpected error |

### `PlanService` (`services/plan_service.py`)

Re-exported from `app/platform/plans/services/plan_service.py`. Only
`seed_defaults()` is called from the CLI (`flask seed-platform`).

---

## Routes (prefix `/platform/tenants`)

| Method | Path | Endpoint | Purpose |
|---|---|---|---|
| GET | `/` | `platform_tenants.list_tenants` | List all tenants (platform admin) |
| GET/POST | `/signup` | `platform_tenants.signup` | Quick signup form (invite/internal) |
| GET | `/<id>` | `platform_tenants.view_tenant` | Tenant detail |
| GET/POST | `/<id>/suspend` | `platform_tenants.suspend_tenant` | Suspend a tenant |

The public wizard has its own routes under `/signup` (see
`app/tenants/onboarding`).

---

## Permissions

Declared in `permissions.py`; the mapping to roles lives in
`app/core/security/rbac.py`.

| Permission | Roles with it |
|---|---|
| `tenant.*` (wildcard) | `tenant_admin` |
| `platform.tenants.read` | `platform_admin` |
| `platform.tenants.write` | `platform_admin` |

**Phase 1 Part 4 change:** the platform admin console owns
`platform.tenants.*`; `tenant_admin` retains `tenant.*` for its own
tenant only. The console routes are in `app/platform/admin`, not here.

---

## Events (blinker signals)

Declared in `app/signals.py`. This module publishes:

| Signal | When | Payload |
|---|---|---|
| `tenant.provisioned` | After a tenant is created (both signup paths) | `tenant`, `admin_email`, `actor_id`, `source` |
| `tenant.suspended` | After a suspend action | `tenant`, `reason`, `by` |
| `tenant.activated` | After an activate action | `tenant`, `by` |
| `tenant.exited` | After an exit action (Phase 1 Part 4) | `tenant`, `reason`, `by` |

Subscribers:

- `app/tenants/notifications/` (Phase 7) — sends welcome SMS/email
- `app/platform/billing/` (Phase 1 Part 2) — creates the first
  invoice for the tenant's trial period (arrives in Phase 7)

This module does not subscribe to any signals.

---

## Templates

Templates live in `templates/tenants/`.
templates/tenants/
├── list.html # tenant list (platform admin)
├── signup.html # quick signup form
├── detail.html # tenant detail
└── suspend.html # suspend confirmation

The templates extend `layouts/base.html` from `app/core/templates/`.

---

## Tests

Tests live in `tests/` and in `app/platform/tenants/tests/`.
tests/
├── integration/
│ ├── test_tenant_provisioning.py # tenant + admin + config + GL
│ └── test_signup_wizard.py # public signup wizard
app/platform/tenants/tests/
└── test_provisioning.py # provisioning in-app tests


The platform admin console's lifecycle tests
(`tests/integration/test_platform_admin.py`) also exercise suspend and
exit through the routes.

---

## Conventions

Follows `docs/18_blueprint_conventions.md`:

- `__init__.py` exports `bp`
- `blueprint.py` defines the blueprint and imports `routes` at the
  bottom
- `routes.py` imports `bp` from `.blueprint` (never from `.`)
- Services never import another blueprint's models — they call the
  other blueprint's service
- All ORM operations that touch tenant-scoped tables must run inside
  an app context

---

## Notes for future work

- **Platform admin console (Phase 1 Part 4):** ✅ delivered. Tenant
  suspend, exit, and plan change now route through
  `app.platform.admin.services.admin_service`. The console's routes
  own the `platform.tenants.*` permissions.
- **Custom domains (Phase 11):** `TenantDomain` records are already
  stored; DNS verification and SSL provisioning arrive later.
- **Feature flags enforcement (Phase 1 Part 8):** flags are stored
  but not yet enforced in middleware.
- **`TenantSignup` model:** now lives in
  `app/tenants/onboarding/models.py`. This module imports it
  explicitly; do not redefine it here (SQLAlchemy refuses duplicate
  table names in one metadata registry).

---

## References

- `docs/06_data_model.md` §3 (Platform tables)
- `docs/07_multi_tenancy.md`
- `docs/19_implementation_document.md` §17.1 (Plans), §17.3 (Signup wizard)
- `docs/21_development_phases.md`
- `docs/adr/0015-signup-lifecycle.md` — the two signup paths
- `docs/adr/0017-platform-admin-role-split.md` — the platform admin role
- `app/platform/admin/README.md`
- `app/tenants/onboarding/README.md`