"""
Feature flag model.

`TenantFeatureFlag` — a per-tenant override of a flag's default state.
Absence of a row means "use the default from the registry".

The model used to live in `app/platform/tenants/models.py`. It moved
here in Phase 1 Part 8 to give the features module ownership of its
table, following the same pattern as the `Branch` move to
`app/tenants/organization/models.py`.
"""

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class TenantFeatureFlag(db.Model, TimestampMixin, TenantMixin):
    """Per-tenant feature toggles. RLS: strict.

    Unique: (tenant_id, flag).

    A row's presence means the flag has been explicitly set for the
    tenant. Absence means the flag uses its registry default. Plan
    reconciliation may insert or update rows; the tenant admin UI may
    only change rows whose flag is `manageable_by_tenant=True`.
    """

    __tablename__ = "tenant_feature_flags"
    __table_args__ = (db.UniqueConstraint("tenant_id", "flag", name="ux_tenant_flag"),)

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    flag = db.Column(db.String(60), nullable=False)
    enabled = db.Column(db.Boolean, default=False, nullable=False)

    def __repr__(self) -> str:
        state = "on" if self.enabled else "off"
        return f"<TenantFeatureFlag {self.flag}={state}>"
