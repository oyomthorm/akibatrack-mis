"""
Plan models.

`Plan` and `PlanFeature` are **platform-scoped** — shared across every
tenant, not RLS-protected (ADR-0013). `Subscription` is **tenant-scoped**
and inherits `TenantMixin`; RLS is strict (ADR-0002).

The mixin wires:
  - automatic `tenant_id` stamping on insert (from the contextvar)
  - automatic `WHERE tenant_id = :current` injection on read

Postgres RLS provides the database-level guarantee.
"""

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class Plan(db.Model, TimestampMixin):
    """A subscription tier. Platform-scoped; no RLS (ADR-0013).

    Unique: `code`.
    """

    __tablename__ = "plans"

    id = db.Column(db.BigInteger, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text)
    monthly_price = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    currency = db.Column(db.String(3), nullable=False, default="UGX")
    max_members = db.Column(db.Integer, nullable=False, default=50)
    max_branches = db.Column(db.Integer, nullable=False, default=1)
    max_users = db.Column(db.Integer, nullable=False, default=3)
    is_public = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    active = db.Column(db.Boolean, nullable=False, default=True)

    features = db.relationship(
        "PlanFeature",
        back_populates="plan",
        cascade="all, delete-orphan",
        lazy="joined",
    )
    subscriptions = db.relationship(
        "Subscription",
        back_populates="plan",
        lazy="dynamic",
    )

    def __repr__(self):
        return f"<Plan {self.code}>"

    def feature_enabled(self, code: str) -> bool:
        for f in self.features:
            if f.code == code:
                return f.enabled
        return False

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "monthly_price": str(self.monthly_price),
            "currency": self.currency,
            "max_members": self.max_members,
            "max_branches": self.max_branches,
            "max_users": self.max_users,
            "features": [f.to_dict() for f in self.features],
        }


class PlanFeature(db.Model, TimestampMixin):
    """A capability attached to a plan. Platform-scoped; no RLS (ADR-0013).

    Unique: `(plan_id, code)`.
    """

    __tablename__ = "plan_features"
    __table_args__ = (db.UniqueConstraint("plan_id", "code", name="ux_plan_feature_code"),)

    id = db.Column(db.BigInteger, primary_key=True)
    plan_id = db.Column(
        db.BigInteger,
        db.ForeignKey("plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code = db.Column(db.String(40), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    limit_value = db.Column(db.Integer, nullable=True)
    description = db.Column(db.String(200))

    plan = db.relationship("Plan", back_populates="features")

    def to_dict(self):
        return {
            "code": self.code,
            "enabled": self.enabled,
            "limit_value": self.limit_value,
            "description": self.description,
        }


class Subscription(db.Model, TimestampMixin, TenantMixin):
    """A tenant's active subscription to a plan. Tenant-scoped; RLS strict.

    Business rule: at most one `active` subscription per tenant. Switching
    plans cancels the prior active row and inserts a new one, both in the
    same transaction (`SubscriptionService.subscribe`).
    """

    __tablename__ = "subscriptions"
    __table_args__ = (db.Index("ix_subscriptions_tenant_status", "tenant_id", "status"),)

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    plan_id = db.Column(
        db.BigInteger,
        db.ForeignKey("plans.id"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(20), nullable=False, default="active")
    started_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
    )
    current_period_start = db.Column(db.DateTime(timezone=True))
    current_period_end = db.Column(db.DateTime(timezone=True))
    cancelled_at = db.Column(db.DateTime(timezone=True))
    notes = db.Column(db.Text)

    plan = db.relationship("Plan", back_populates="subscriptions")

    def __repr__(self):
        return f"<Subscription t={self.tenant_id} p={self.plan_id} {self.status}>"

    def to_dict(self):
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "plan_id": self.plan_id,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "current_period_start": (
                self.current_period_start.isoformat() if self.current_period_start else None
            ),
            "current_period_end": (
                self.current_period_end.isoformat() if self.current_period_end else None
            ),
            "cancelled_at": (self.cancelled_at.isoformat() if self.cancelled_at else None),
            "notes": self.notes,
        }
