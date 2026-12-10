"""Segregation-of-duties operating mode (ADR-0058 D2, D6).

Two modes (D2):

  * FULL     -- all ADR-0057 D5 structural rules enforced; self-approval
                refused everywhere.
  * LIMITED  -- structural rules suspended; self-approval permitted where
                ADR-0025 permits. Critical-path transactions (D4) remain
                dual-controlled in both modes.

Storage: ``TenantConfig.settings["sod_operating_mode"]`` (JSON, no
migration). Absent key defaults to LIMITED per D2.

Graduation prompt (D6): weekly task compares the tenant's
``privileged_user_count`` against ``DEFAULT_GRADUATION_TRIGGER``.
Non-blocking -- the count is a heuristic, not a proof. Caller decides
whether to prompt.

This module intentionally does NOT:

  * Own materiality thresholds (D3 says thresholds unchanged from
    ADR-0025 D1 -- ``savings/services/maker_checker_service.get_threshold``
    remains the source).
  * Emit the UMRA disclosure block (D5 -- deferred to Phase 11, debt
    recorded in the Phase 10.3b handoff close).

The audit emission for mode changes uses ``emit_audit_event`` (10.3b-1
addition to ``app/core/security/audit.py``). Two audit rows are
produced per mode change: the automatic listener row for the
``tenant_configs`` JSON mutation, plus a ``sod.mode_changed`` semantic
row from this module. Both hash-chain correctly because
``emit_audit_event`` reads the cache that the automatic listener's
``after_flush`` populates.
"""

from __future__ import annotations

from .audit import emit_audit_event

# Mode enum (D2). String constants, not a DB enum -- the ADR keeps the
# mode in JSON settings and CHECK constraints on enum-shaped JSON keys
# are noisy in Postgres. Application-layer validation is ``set_sod_mode``.
SOD_FULL = "FULL"
SOD_LIMITED = "LIMITED"
DEFAULT_SOD_MODE = SOD_LIMITED

# Graduation trigger (D6): "3 distinct privileged users with
# non-overlapping roles" is the minimum that can satisfy Chair +
# Treasurer + teller independence. Non-blocking prompt, not a hard gate.
DEFAULT_GRADUATION_TRIGGER = 3

# Privileged roles for the graduation count. The SACCO structural
# separations in D5 require distinct humans in Chair, Treasurer, and
# teller seats. This set is the union of roles that hold any of those
# seats plus the read-only auditor (an SACCO staffed entirely by
# operational roles cannot satisfy the structural rules regardless of
# the auditor's presence -- but a tenant with an auditor is at least
# 3-staffed and closer to graduation). Deliberately narrow: loan_officer
# excluded (operational, not financial authority for the structural
# rules); group_* roles excluded (group edition has its own model per
# ADR-0058 Revisit criteria -- if a group customer needs this model,
# extend there). Editing this set is a policy change; R2 should record
# any adjustment.
PRIVILEGED_ROLES = frozenset(
    {
        "tenant_admin",
        "manager",
        "accountant",
        "teller",
        "auditor",
    }
)


class SodError(Exception):
    """Raised by ``set_sod_mode`` for invalid input or missing config."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def is_sod_enforced() -> bool:
    """Return True if SOD enforcement is active for the current tenant.

    Consults the ``sod`` feature flag, which is edition-gated: True for
    sacco / moneylender / hybrid, False for group (vsla). The flag
    resolver walks per-tenant override -> FLAG_DEFAULTS_BY_EDITION ->
    FeatureSpec.default -> False, so this function is safe to call from
    any enforcement decision site.

    Safe to call in any tenant context. Returns False when no tenant is
    set (feature service handles the no-tenant ph; see [93] session 26
    for the has_app_context guard on the template-facing helper — this
    function follows the same convention: no tenant -> no enforcement).
    """
    from ...tenants.features.services.feature_service import FeatureService

    return FeatureService.is_enabled("sod")


def current_sod_mode(tenant_id: int) -> str:
    """Return the tenant's operating mode (FULL or LIMITED).

    Defaults to LIMITED when the config row is absent, the ``settings``
    column is NULL/non-dict, or the key holds an unrecognised value.
    Matches D2's "Default for new SACCO tenants: LIMITED."

    Read path is a single ``tenant_configs`` query. RLS scopes it to
    the calling tenant; a cross-tenant read returns ``None`` and
    defaults to LIMITED, which is the safe failure.
    """
    from ...extensions import db
    from ...platform.tenants.models import TenantConfig

    config = (
        db.session.query(TenantConfig)
        .filter(TenantConfig.tenant_id == int(tenant_id))
        .one_or_none()
    )
    if config is None:
        return DEFAULT_SOD_MODE
    settings = getattr(config, "settings", None)
    if not isinstance(settings, dict):
        return DEFAULT_SOD_MODE
    mode = settings.get("sod_operating_mode")
    if mode in (SOD_FULL, SOD_LIMITED):
        return mode
    return DEFAULT_SOD_MODE


def set_sod_mode(
    tenant_id: int,
    mode: str,
    actor_user_id: int | None = None,
) -> None:
    """Change the tenant's operating mode. Caller commits.

    Enforces valid enum (SOD_FULL or SOD_LIMITED). No-op when the mode
    is unchanged -- an operator re-clicking the same mode does NOT
    produce audit noise or a JSON dirty flag.

    Emits ``sod.mode_changed`` (D7) after the flush, so the automatic
    listener's ``tenant_configs`` audit row lands first and the manual
    semantic row chains from it. The order is deliberate: readers see
    "config updated" then "mode changed", which matches the causal
    order.

    Raises ``SodError("invalid_mode")`` for a bad value,
    ``SodError("config_not_found")`` when the tenant has no
    ``TenantConfig`` row.
    """
    if mode not in (SOD_FULL, SOD_LIMITED):
        raise SodError(
            "invalid_mode",
            f"mode must be {SOD_FULL!r} or {SOD_LIMITED!r}, got {mode!r}",
        )

    from ...extensions import db
    from ...platform.tenants.models import TenantConfig

    config = (
        db.session.query(TenantConfig)
        .filter(TenantConfig.tenant_id == int(tenant_id))
        .one_or_none()
    )
    if config is None:
        raise SodError(
            "config_not_found",
            f"No TenantConfig for tenant {tenant_id}",
        )

    existing_settings = getattr(config, "settings", None)
    old_mode = (
        existing_settings.get("sod_operating_mode", DEFAULT_SOD_MODE)
        if isinstance(existing_settings, dict)
        else DEFAULT_SOD_MODE
    )
    if old_mode == mode:
        return

    new_settings = dict(existing_settings) if isinstance(existing_settings, dict) else {}
    new_settings["sod_operating_mode"] = mode
    config.settings = new_settings

    # Flush so the auto-listener writes the tenant_configs update row
    # AND populates _AUDIT_LAST_HASH before we compute the manual row's
    # prev_hash.
    db.session.flush()

    emit_audit_event(
        action="sod.mode_changed",
        entity="tenant_configs",
        entity_id=config.id,
        old_value={"sod_operating_mode": old_mode},
        new_value={"sod_operating_mode": mode},
        tenant_id=int(tenant_id),
        actor_user_id=actor_user_id,
    )


def privileged_user_count(tenant_id: int) -> int:
    """Count active users whose role is in ``PRIVILEGED_ROLES``.

    Matches D6's "distinct privileged users" count. Uses ``Role.name``
    match against system roles (``tenant_id IS NULL``) so per-tenant
    role rows (if any future feature adds them) do not double-count.
    """
    from ...extensions import db
    from ...tenants.identity.models import Role, User

    role_ids = {
        r.id
        for r in db.session.query(Role)
        .filter(
            Role.name.in_(PRIVILEGED_ROLES),
            Role.tenant_id.is_(None),
        )
        .all()
    }
    if not role_ids:
        return 0

    return int(
        db.session.query(User)
        .filter(
            User.tenant_id == int(tenant_id),
            User.role_id.in_(role_ids),
            User.active.is_(True),
            User.deleted_at.is_(None),
        )
        .count()
    )


def is_graduation_eligible(
    tenant_id: int,
    trigger: int = DEFAULT_GRADUATION_TRIGGER,
) -> bool:
    """True when ``privileged_user_count`` meets or exceeds ``trigger``.

    Per D6 the trigger is tenant-overridable upward (4, 5, 7) but not
    downward (2). Enforcement of the "not downward" rule lives in the
    mode-page form when it exposes the override -- this function
    accepts whatever ``trigger`` the caller supplies.
    """
    return privileged_user_count(tenant_id) >= int(trigger)
