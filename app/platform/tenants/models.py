"""
Platform tenant models.

`Tenant` is the root of the schema. It has no `tenant_id` column and is
not RLS-protected. Every other model in this file is tenant-scoped and
inherits `TenantMixin`, which wires:

  - automatic `tenant_id` stamping on insert (from the contextvar)
  - automatic `WHERE tenant_id = :current` injection on read

Postgres RLS provides the second, database-level guarantee (see ADR-0002).

Note: `TenantSignup` is NOT defined here. It lives in
`app/tenants/onboarding/models.py` — the onboarding module owns the
signup-staging concern. Do not redefine it in this file (SQLAlchemy
refuses duplicate table names in one metadata registry).
"""

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class Tenant(db.Model, TimestampMixin):
    """Root of the schema. One row per SACCO or Group on the platform.

    No `TenantMixin` — this table IS the tenant. RLS is disabled;
    see ADR-0002 §4.
    """

    __tablename__ = "tenants"

    id = db.Column(db.BigInteger, primary_key=True)
    slug = db.Column(db.String(40), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    legal_name = db.Column(db.String(200))
    umra_license_no = db.Column(db.String(60))
    tin = db.Column(db.String(20))
    edition = db.Column(db.String(20), nullable=False, default="sacco")
    plan = db.Column(db.String(20), nullable=False, default="free")
    status = db.Column(db.String(20), nullable=False, default="trial")
    primary_domain = db.Column(db.String(120), unique=True)
    data_region = db.Column(db.String(20), nullable=False, default="af-south-1")

    # --- Reserved columns (ADR-0038) ---
    #
    # These columns exist so that a future union/hierarchy feature
    # (v1.5) and a future multi-country deployment (v2) do not
    # require a migration on `tenants` with active tenants. No
    # code reads them yet; the schema-drift test is the only thing
    # that touches them.
    #
    # See docs/adr/0038-tenant-hierarchy-and-multicountry.md.

    country_code = db.Column(
        db.String(2),
        nullable=False,
        default="UG",
        server_default="UG",
        index=True,
    )
    entity_type = db.Column(
        db.String(20),
        nullable=False,
        default="sacco",
        server_default="sacco",
    )
    parent_tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "tenants.id",
            ondelete="SET NULL",
            name="fk_tenants_parent_tenant",
        ),
        nullable=True,
        index=True,
    )

    __table_args__ = (
        db.CheckConstraint(
            "entity_type IN ('sacco', 'group', 'union', 'platform')",
            name="ck_tenants_entity_type",
        ),
    )

    config = db.relationship(
        "TenantConfig",
        back_populates="tenant",
        uselist=False,
        cascade="all, delete-orphan",
    )
    domains = db.relationship(
        "TenantDomain",
        back_populates="tenant",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def __repr__(self):
        return f"<Tenant {self.slug}>"


class TenantConfig(db.Model, TimestampMixin, TenantMixin):
    """Per-tenant settings. 1:1 with `Tenant`. RLS: strict."""

    __tablename__ = "tenant_configs"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        unique=True,
        nullable=False,
        index=True,
    )
    currency = db.Column(db.String(3), default="UGX", nullable=False)
    timezone = db.Column(db.String(40), default="Africa/Kampala", nullable=False)
    fiscal_year_start_month = db.Column(db.Integer, default=1, nullable=False)
    default_interest_rate = db.Column(db.Numeric(5, 2), default=15)
    settings = db.Column(db.JSON, default=dict)

    tenant = db.relationship("Tenant", back_populates="config")


class TenantDomain(db.Model, TimestampMixin, TenantMixin):
    """Custom domains per tenant. Verified via DNS TXT (Phase 11).

    RLS: strict.
    """

    __tablename__ = "tenant_domains"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    domain = db.Column(db.String(120), unique=True, nullable=False, index=True)
    verified = db.Column(db.Boolean, default=False)

    tenant = db.relationship("Tenant", back_populates="domains")
