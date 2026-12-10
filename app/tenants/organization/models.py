"""
Organization models.

`Branch` — a physical or logical location of a SACCO. Tenant-scoped,
RLS-protected. Unique `code` per tenant.
"""

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class Branch(db.Model, TimestampMixin, TenantMixin):
    """Branch offices of a tenant.

    RLS: strict (part of TENANT_TABLES).

    Unique: (tenant_id, code).

    Lifecycle:
      - Created by `BranchService.create()` or `ensure_default()`.
      - Deactivated via `BranchService.set_active()`.
      - Deleted via `BranchService.delete()` — refused if any users
        are assigned.
    """

    __tablename__ = "branches"
    __table_args__ = (db.UniqueConstraint("tenant_id", "code", name="ux_branch_tenant_code"),)

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    code = db.Column(db.String(20), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(200))
    phone = db.Column(db.String(20))
    active = db.Column(db.Boolean, nullable=False, default=True)

    def __repr__(self):
        return f"<Branch {self.code} {self.name}>"
