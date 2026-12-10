"""
Feature flag service.

Determines a flag's state for the current tenant, caches the answer
per request, and reconciles flags with a plan.

Resolution order for a flag's state:

  1. If a `tenant_feature_flags` row exists for (tenant, flag), use
     its `enabled` value (per-tenant override, highest priority).
  2. Otherwise, if the flag is edition-gated (FLAG_DEFAULTS_BY_EDITION
     in registry.py, ADR-0053 D4), use the current edition's default.
  3. Otherwise, use the registry default for the flag.
  4. If the flag is unknown, return False.

The service caches the resolved flags in a dict that is:

  - **Request-scoped**: cleared at the end of each request via a
    `teardown_request` hook.
  - **Tenant-keyed**: entries are keyed by `(tenant_id, flag)` so
    different tenants never share a cached value.

Why not `flask.g` alone? `g` is app-context-scoped, not
request-scoped. In production, the app context is pushed and popped
per request, so `g` behaves like a request-scoped dict. In tests, an
outer app context can persist across requests, which means `g` would
leak between requests. The explicit `teardown_request` hook and the
tenant-keyed entries make the cache correct in both cases.
"""

from flask import g

from app.editions import get_flags

from ....core.editions import current_edition
from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..models import TenantFeatureFlag
from ..registry import (
    all_flags,
    get as get_spec,
    is_known,
)


class FeatureError(Exception):
    """Raised for business-rule violations. Carries a code and message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class FeatureService:
    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    @staticmethod
    def is_enabled(flag: str) -> bool:
        """Return True if `flag` is enabled for the current tenant."""
        tid = get_tenant_id()
        cache = _get_cache()
        key = (tid, flag)
        if key in cache:
            return cache[key]

        enabled = _resolve(flag)
        cache[key] = enabled
        return enabled

    @staticmethod
    def list_for_tenant() -> list[dict]:
        """Return every registered flag with its current state."""
        tid = get_tenant_id()
        cache = _get_cache()
        rows = []
        for spec in all_flags():
            key = (tid, spec.name)
            enabled = cache.get(key)
            if enabled is None:
                enabled = _resolve(spec.name)
                cache[key] = enabled
            rows.append(
                {
                    "name": spec.name,
                    "label": spec.label,
                    "description": spec.description,
                    "enabled": enabled,
                    "manageable": spec.manageable_by_tenant,
                    "minimum_plan": spec.minimum_plan,
                }
            )
        return rows

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    @staticmethod
    def set_flag(flag: str, enabled: bool) -> TenantFeatureFlag:
        """Set `flag` for the current tenant.

        Creates or updates the row. Refuses to change flags that are
        plan-gated (manageable_by_tenant=False).
        """
        spec = get_spec(flag)
        if spec is None:
            raise FeatureError("unknown_flag", f"Unknown feature flag {flag!r}.")
        if not spec.manageable_by_tenant:
            raise FeatureError(
                "plan_gated",
                f"Flag {flag!r} is managed by the tenant's plan and "
                f"cannot be toggled manually.",
            )

        row = TenantFeatureFlag.query.filter_by(flag=flag).first()
        if row is None:
            row = TenantFeatureFlag(flag=flag, enabled=enabled)
            db.session.add(row)
        else:
            row.enabled = enabled
        db.session.commit()

        _clear_cache()
        return row

    @staticmethod
    def reconcile_with_plan(plan, tenant_id: int | None = None) -> None:
        """Align the given tenant's flags with the given plan.

        `tenant_id` defaults to the current context's tenant. Callers
        that run outside a tenant request — the platform admin console
        is the main one — must pass `tenant_id` explicitly, because
        the platform-admin context has no tenant.

        For each `plan_feature`:
          - If the flag is plan-gated, set the tenant's override to
            match `plan_feature.enabled`.
          - If the flag is tenant-manageable, leave it alone.

        Flags not present in the plan are left as-is.
        """
        if plan is None:
            return

        if tenant_id is None:
            tenant_id = get_tenant_id()
        if tenant_id is None:
            return

        # Filter by tenant_id explicitly. Under the platform-admin
        # context, RLS permits cross-tenant reads, so relying on the
        # ORM/RLS filter alone would return every tenant's rows.
        existing = {r.flag: r for r in TenantFeatureFlag.query.filter_by(tenant_id=tenant_id).all()}

        for pf in plan.features:
            spec = get_spec(pf.code)
            if spec is None:
                continue
            if spec.manageable_by_tenant:
                continue

            row = existing.get(pf.code)
            if row is None:
                db.session.add(
                    TenantFeatureFlag(
                        tenant_id=tenant_id,
                        flag=pf.code,
                        enabled=bool(pf.enabled),
                    )
                )
            else:
                row.enabled = bool(pf.enabled)

        db.session.commit()
        _clear_cache()

    # ------------------------------------------------------------------
    # Registry access
    # ------------------------------------------------------------------

    @staticmethod
    def is_known_flag(flag: str) -> bool:
        return is_known(flag)

    @staticmethod
    def all_specs():
        return all_flags()


# ---------------------------------------------------------------------------
# Per-request cache
# ---------------------------------------------------------------------------


def _get_cache() -> dict:
    """Return the per-request flags cache, creating it if needed."""
    if not hasattr(g, "_feature_flags_cache"):
        g._feature_flags_cache = {}
    return g._feature_flags_cache


def _clear_cache() -> None:
    """Drop the per-request cache. Called after any write."""
    if hasattr(g, "_feature_flags_cache"):
        del g._feature_flags_cache


def _resolve(flag: str) -> bool:
    """Resolve a flag's current state from the DB or registry default.

    The query runs under the current tenant context; RLS and the ORM
    filter scope it automatically. Under a platform-admin context,
    `TenantFeatureFlag.query.all()` would return every tenant's rows,
    so `_resolve` is not used from that context — callers that need
    a tenant-specific answer pass `tenant_id` explicitly via
    `reconcile_with_plan`.
    """
    spec = get_spec(flag)
    if spec is None:
        return False

    # 1. Per-tenant override row (highest priority).
    row = TenantFeatureFlag.query.filter_by(flag=flag).first()
    if row is not None:
        return bool(row.enabled)

    # 2. Edition default (ADR-0053 D4). Falls through when the flag is
    #    not edition-gated for the current tenant's edition.
    edition = current_edition()
    by_edition = get_flags(edition)
    if flag in by_edition:
        return by_edition[flag]

    # 3. Registry default.
    return spec.default
