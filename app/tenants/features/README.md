# Tenants — Features

Per-tenant feature flags.

## Models
- `TenantFeatureFlag` — a per-tenant override of a flag's default
  state. Absence of a row means "use the registry default". Unique
  `(tenant_id, flag)`.

## Registry
- `app/tenants/features/registry.py` — the catalog of known flags.
  Every flag has a name, label, description, default, and a flag
  for whether the tenant can toggle it. `manageable_by_tenant=False`
  means the flag is controlled by the tenant's plan.

## Services
- `feature_service`:
  - `is_enabled(flag)` — resolve a flag's state for the current
    tenant, cached per request.
  - `list_for_tenant()` — all registered flags with their state.
  - `set_flag(flag, enabled)` — write a tenant-manageable flag.
  - `reconcile_with_plan(plan)` — align tenant flags with the
    current plan's features. Called by `SubscriptionService.subscribe`.

## Routes (prefix `/features`)
- `GET  /` — list all flags with their current state.
- `POST /<flag>/toggle` — toggle a tenant-manageable flag.

## Enforcement
- `@require_feature("flag_name")` in
  `app/core/security/features.py` aborts 404 when a flag is off.

  Order of decorators:

      @bp.route("/api/keys")
      @login_required
      @require_permission("apikeys.read")
      @require_feature("api_access")
      def list_keys():
          ...

  Authentication, then authorization, then feature availability.

## Events
- Publishes: none (planned: `feature.enabled`, `feature.disabled`).
- Subscribes: none.

## Permissions
- `features.read` — view the flags list.
- `features.write` — toggle a tenant-manageable flag.

## Notes
- **Plan-gated flags cannot be toggled by the tenant.** They are
  set by `reconcile_with_plan()` when the tenant's subscription
  changes. The UI shows them read-only.
- **404 not 403 for `@require_feature`.** A feature that isn't
  enabled does not exist for the tenant. Returning 403 would leak
  the feature's existence.
- **The registry is the source of truth.** Adding a flag means
  adding an entry to `FLAGS` in `registry.py` and, if plan-gated,
  a corresponding `plan_features` row.