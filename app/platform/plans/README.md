# Platform — Plans

Subscription tiers offered by the SaaS platform. Every tenant
subscribes to one plan. Plans drive feature limits (max members,
branches, users) and pricing.

This module is the commercial foundation of the platform. Its sibling,
`app/platform/billing/`, uses plan data to issue invoices.

**Phase introduced:** Phase 1 Part 1.
**Related ADRs:** ADR-0013 (plans are platform-scoped, not RLS-protected),
ADR-0014 (invoice numbering and Billing-vs-Payments naming).

---

## Responsibilities

- Define the catalogue of subscription tiers (Free, Standard, Premium,
  Enterprise).
- Define per-plan feature flags (SMS, API, custom domain, on-prem).
- Track the active subscription for each tenant.
- Provide an admin UI for platform staff to manage the catalogue.
- Seed the default plans and features idempotently.

**Not in scope:**

- Billing and invoicing (see `app/platform/billing/`).
- Payment processing (see `app/platform/billing/` and, in Phase 7,
  `app/tenants/payments/`).
- Tenant provisioning (see `app/core/tenancy/provisioning.py`).
- Plan-based feature enforcement in the request path (see Phase 1 Part 8
  feature flags middleware, planned).

---

## Models

Defined in `app/platform/plans/models.py`.

### `Plan`

A subscription tier.

| Field | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `code` | `VARCHAR(40) UNIQUE` | `free`, `standard`, `premium`, `enterprise` |
| `name` | `VARCHAR(80)` | Display name |
| `description` | `TEXT` | |
| `monthly_price` | `NUMERIC(18, 2)` | 0 for Free and Enterprise (negotiated) |
| `currency` | `VARCHAR(3)` | Default `UGX` |
| `max_members` | `INTEGER` | e.g. 50, 500, 2000, 100000 |
| `max_branches` | `INTEGER` | |
| `max_users` | `INTEGER` | |
| `is_public` | `BOOLEAN` | Visible on the public signup page |
| `sort_order` | `INTEGER` | Display ordering |
| `active` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

**RLS:** disabled. `Plan` is platform-scoped (see ADR-0013). Rows are
shared across all tenants.

**Unique:** `code`.

**Relationships:**

- `features` — one `PlanFeature` per capability (`lazy="joined"`)
- `subscriptions` — the tenants currently on this plan (`lazy="dynamic"`)

### `PlanFeature`

A capability attached to a plan.

| Field | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `plan_id` | `BIGINT FK` | → `plans.id`, ON DELETE CASCADE |
| `code` | `VARCHAR(40)` | `core`, `sms`, `api_access`, `custom_domain`, `on_prem` |
| `enabled` | `BOOLEAN` | |
| `limit_value` | `INTEGER` | Optional numeric limit (e.g., monthly SMS quota) |
| `description` | `VARCHAR(200)` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

**RLS:** disabled. Platform-scoped.

**Unique:** `(plan_id, code)`.

### `Subscription`

The active plan for a tenant.

| Field | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | → `tenants.id` |
| `plan_id` | `BIGINT FK` | → `plans.id` |
| `status` | `VARCHAR(20)` | `active` / `past_due` / `cancelled` / `trial` / `suspended` |
| `started_at` | `TIMESTAMPTZ` | |
| `current_period_start` | `TIMESTAMPTZ` | |
| `current_period_end` | `TIMESTAMPTZ` | |
| `cancelled_at` | `TIMESTAMPTZ` | |
| `notes` | `TEXT` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

**RLS:** strict. `Subscription` is tenant-scoped data.

**Mixin:** inherits `TenantMixin` — automatic `tenant_id` stamping on
insert and `WHERE tenant_id = :current` filtering on read (ADR-0002).

**Indexes:** `(tenant_id)`, `(plan_id)`, `(tenant_id, status)`.

**Check:** `status IN ('active','past_due','cancelled','trial','suspended')`.

**Business rule:** at most one `active` subscription per tenant.
Switching plans cancels the prior active row and inserts a new one,
both in the same transaction (`SubscriptionService.subscribe`).

---

## Services

Defined in `app/platform/plans/services/plan_service.py`.

### `PlanService`

| Method | Purpose |
|---|---|
| `list_active()` | All active plans, ordered by `sort_order`, then price |
| `list_public()` | Active plans where `is_public=True` — for the signup page |
| `get_by_code(code)` | Look up an active plan by code |
| `create_plan(data)` | Insert a new plan |
| `update_plan(plan, data)` | Update a plan in place |
| `add_feature(plan, data)` | Attach a `PlanFeature` to a plan |
| `remove_feature(plan, code)` | Delete a `PlanFeature` |
| `seed_defaults()` | Idempotently create/update the 4 default plans |

`seed_defaults()` is called by `flask seed-platform` and by the test
fixture `app/conftest.py` so the test suite always has a baseline.

### `SubscriptionService`

| Method | Purpose |
|---|---|
| `get_current(tenant_id=None)` | The tenant's active subscription (uses contextvar if no id) |
| `subscribe(tenant_id, plan_code, notes=None)` | Cancel prior active, insert new active |
| `cancel(tenant_id)` | Mark the active subscription cancelled |
| `subscriber_count(plan_id)` | Count of active subscriptions on a plan |

---

## Routes

Defined in `app/platform/plans/routes.py`. Mounted at `/platform/plans/`.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/` | `plans.read` | List all plans with subscriber counts |
| GET/POST | `/new` | `plans.write` | Create a plan |
| GET | `/<id>` | `plans.read` | Plan detail with feature management |
| GET/POST | `/<id>/edit` | `plans.write` | Edit plan properties |
| POST | `/<id>/features` | `plans.write` | Add a feature to a plan |
| POST | `/<id>/features/<code>/delete` | `plans.write` | Remove a feature |

All routes are `@login_required`. Until the platform admin console
arrives (Phase 1 Part 4), the `tenant_admin` role is granted
`plans.read` / `plans.write` so the module can be developed and tested.
The intent is to move these permissions to a dedicated `platform_admin`
role in Part 4.

---

## Permissions

Declared in `app/platform/plans/permissions.py`.

| Permission | Grants |
|---|---|
| `plans.read` | View plans and features |
| `plans.write` | Create, edit, delete plans and features |

Current role mapping:

| Role | `plans.read` | `plans.write` |
|---|---|---|
| `platform_admin` | ✅ (via `*`) | ✅ (via `*`) |
| `tenant_admin` | ✅ | ✅ |
| Others | — | — |

---

## Templates

Under `app/platform/plans/templates/plans/`.

| File | Purpose |
|---|---|
| `list.html` | Table of plans with subscriber counts and status badges |
| `detail.html` | Plan properties + feature list + "add feature" form |
| `form.html` | Create/edit form |
| `index.html` | Placeholder landing page for the module |

The earlier `subscribe.html` stub was removed in the Phase 1 Part 3
cleanup. Plan selection during signup is handled by
`app/tenants/onboarding/`, and invoice display by
`app/platform/billing/`.

---

## Events

**Published:** none.

**Subscribed:** none.

`tenant_provisioned` signal handlers (in later phases) may attach a
subscription based on the plan chosen at signup. Today, the
`ProvisioningService` inserts a `Subscription` directly.

---

## Cross-module dependencies

Depends on:

- `app.core.models.base` — `TimestampMixin`, `TenantMixin`
- `app.core.tenancy.context` — `get_tenant_id()` for `SubscriptionService`
- `app.extensions.db`
- `app.core.security.rbac` — `require_permission`

Consumed by:

- `app.platform.billing` — reads `Plan` to price invoices
- `app.platform.tenants` — reads `PlanService.list_public()` on signup
- `app.tenants.onboarding` — reads `PlanService.list_public()` for the wizard
- `app.cli` — `flask seed-platform` calls `PlanService.seed_defaults()`

---

## Data model conventions

- Platform-scoped table (no RLS): `plans`, `plan_features`
- Tenant-scoped table (RLS strict, inherits `TenantMixin`): `subscriptions`
- `subscriptions` is listed in `TENANT_TABLES` in `app/conftest.py`
  so the test fixture reapplies its RLS policy.

---

## Seed data

`PlanService.seed_defaults()` ensures the following:

| Code | Name | Monthly (UGX) | Max members | Max branches | Max users | Public |
|---|---|---|---|---|---|---|
| `free` | Free | 0 | 50 | 1 | 3 | yes |
| `standard` | Standard | 150,000 | 500 | 3 | 20 | yes |
| `premium` | Premium | 400,000 | 2,000 | 10 | 100 | yes |
| `enterprise` | Enterprise | 0 (negotiated) | 100,000 | 100 | 1,000 | no |

| Feature | Free | Standard | Premium | Enterprise |
|---|---|---|---|---|
| `core` | ✅ | ✅ | ✅ | ✅ |
| `sms` | — | ✅ | ✅ | ✅ |
| `api_access` | — | — | ✅ | ✅ |
| `custom_domain` | — | — | ✅ | ✅ |
| `on_prem` | — | — | — | ✅ |

The same seed is applied by the migration `0006_plans` for existing
installs and by `seed_defaults()` for ongoing consistency.

---

## Testing

Tests live in `tests/integration/` and `app/platform/plans/tests/`
(the latter to be added in Phase 1 Part 11).

The `test_billing_flow.py` suite indirectly exercises plans through
`SubscriptionService.subscribe()`.

---

## Gotchas

1. **`plans` and `plan_features` are NOT RLS-protected.** They are a
   shared platform catalogue. See ADR-0013.
2. **`subscriptions` IS RLS-protected.** It is tenant data and inherits
   `TenantMixin`.
3. **`seed_defaults()` is idempotent.** It updates existing rows to
   current defaults. If a plan's pricing was customized in production,
   calling this method will overwrite it.
4. **Plan changes do not alter historical invoices.** Invoices snapshot
   the price at issue time.
5. **Only one `active` subscription per tenant is allowed** by
   convention. There's no DB constraint enforcing it. Any code path
   that creates a subscription must first cancel the prior active one
   (`SubscriptionService.subscribe` does this).

---

## Roadmap

- **Phase 1 Part 4 (Platform admin console):** introduce a
  `platform_admin` role; move `plans.write` off `tenant_admin`.
- **Phase 1 Part 8 (Feature flags):** enforce `plan_features` in the
  request path (e.g., `sms` feature disables SMS sending).
- **Phase 1 Part 11:** add dedicated `test_plans.py` integration tests.
- **Phase 11 (GA):** per-tenant overrides and custom enterprise plans
  (`tenant_plans` table with strict RLS).