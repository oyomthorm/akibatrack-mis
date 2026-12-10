"""
Feature flag registry.

The single source of truth for what flags exist, what they mean, and
who controls them.

A flag is one of two kinds:

  - **Plan-gated** (`manageable_by_tenant=False`): the tenant's plan
    determines whether the flag is on. Tenants can see them but not
    change them. Changing the plan reconciles them via
    `FeatureService.reconcile_with_plan()`.

  - **Tenant-manageable** (`manageable_by_tenant=True`): the tenant
    admin can toggle the flag from the UI. Plan changes do not affect
    them.

Adding a flag:

  1. Add an entry to `FLAGS` below.
  2. Add the corresponding `plan_features` row in the plans module
     (if it's plan-gated).
  3. Reference it in code via `@require_feature("flag_name")` or
     `FeatureService.is_enabled("flag_name")`.

The `plan_code` field is informational: it names the minimum plan
that unlocks the flag. It is not used for enforcement; plan features
are the enforcement mechanism.
"""

from dataclasses import dataclass

from app.editions.flags import FLAG_DEFAULTS_BY_EDITION as FLAG_DEFAULTS_BY_EDITION


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    label: str
    description: str
    default: bool  # what the flag defaults to when no row exists
    manageable_by_tenant: bool
    minimum_plan: str | None = None  # informational


FLAGS: dict[str, FeatureSpec] = {
    # --- Plan-gated ---------------------------------------------------
    "api_access": FeatureSpec(
        name="api_access",
        label="REST API access",
        description=(
            "Allow the tenant to use the REST API with a JWT issued "
            "for the tenant's admin account."
        ),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="premium",
    ),
    "custom_domain": FeatureSpec(
        name="custom_domain",
        label="Custom domain",
        description=(
            "Allow the tenant to serve their SACCO MIS on their own "
            "domain (e.g. app.acmesacco.ug)."
        ),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="premium",
    ),
    "sms_notifications": FeatureSpec(
        name="sms_notifications",
        label="SMS notifications",
        description=(
            "Send SMS receipts and reminders to members. Usage counts "
            "against the tenant's monthly SMS quota."
        ),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="standard",
    ),
    "bulk_sms": FeatureSpec(
        name="bulk_sms",
        label="Bulk SMS campaigns",
        description=("Send SMS to all or a filtered subset of members. " "Deferred to v1.2."),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="premium",
    ),
    "donor_tracking": FeatureSpec(
        name="donor_tracking",
        label="Donor / NGO reporting",
        description=(
            "Reports and exports designed for NGO program reporting. " "Deferred to v1.5."
        ),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="premium",
    ),
    "agm_pack": FeatureSpec(
        name="agm_pack",
        label="AGM meeting pack",
        description=(
            "Generate the annual general meeting pack (financials, "
            "resolutions, member lists). Deferred to v1.5."
        ),
        default=False,
        manageable_by_tenant=False,
        minimum_plan="premium",
    ),
    # --- Tenant-manageable --------------------------------------------
    "enforce_2fa": FeatureSpec(
        name="enforce_2fa",
        label="Enforce 2FA for privileged roles",
        description=(
            "When on, tenant admins, managers and accountants must "
            "enrol in two-factor authentication before they can log "
            "in. Turn off only if it is disrupting operations."
        ),
        default=True,
        manageable_by_tenant=True,
    ),
    # --- Edition-gated (ADR-0053 D4) ----------------------------------
    # Defaults: True (product semantics say these flags are "on" where
    # the feature exists; edition fallback below disables them per
    # edition where the feature does not exist). Per-tenant override
    # allowed for operators who want to disable savings or shares
    # they don't use.
    "savings": FeatureSpec(
        name="savings",
        label="Savings accounts",
        description=(
            "Savings products and member savings accounts. Disabled "
            "for the moneylender edition (no savings products exist)."
        ),
        default=True,
        manageable_by_tenant=True,
    ),
    "shares": FeatureSpec(
        name="shares",
        label="Shares and dividends",
        description=(
            "Share products, member share accounts, and dividend "
            "declaration. Disabled for the moneylender edition (no "
            "share capital in a moneylender tenant)."
        ),
        default=True,
        manageable_by_tenant=True,
    ),
    "sod": FeatureSpec(
        name="sod",
        label="Segregation of duties",
        description=(
            "Enforce maker-checker approval for critical actions. "
            "Disabled for the group (vsla) edition — cooperative group "
            "operations use their own governance model (ADR-0058 "
            "Revisit criteria). Sacco, moneylender, and hybrid tenants "
            "all enforce SOD."
        ),
        default=True,
        manageable_by_tenant=False,
    ),
}


#: Edition-specific defaults for edition-gated flags (ADR-0053 D4).
#: Consulted by FeatureService._resolve() when no per-tenant override
#: row exists. Flags not listed for an edition fall through to
#: FeatureSpec.default. Editions not listed fall through as well
#: (defensive: an unknown edition gets the FeatureSpec.default).
# FLAG_DEFAULTS_BY_EDITION moved to app/editions/flags.py (B.2, s81).


def all_flags() -> list[FeatureSpec]:
    """Return every registered flag, sorted by name."""
    return sorted(FLAGS.values(), key=lambda s: s.name)


def get(name: str) -> FeatureSpec | None:
    """Return the spec for a flag, or None if it is unknown."""
    return FLAGS.get(name)


def is_known(name: str) -> bool:
    return name in FLAGS
