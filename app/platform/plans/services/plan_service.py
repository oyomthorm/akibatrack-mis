"""
Plan service.

`PlanService` — read/create/update subscription plans. Platform-scoped
(ADR-0013): no RLS, shared across tenants.

`SubscriptionService` — read/create/update a tenant's active plan.
Tenant-scoped: RLS strict.
"""

from datetime import UTC, datetime

from sqlalchemy import desc

from ....extensions import db
from ....tenants.features.services.feature_service import FeatureService
from ..models import Plan, PlanFeature, Subscription


class PlanService:
    @staticmethod
    def list_active() -> list[Plan]:
        return Plan.query.filter_by(active=True).order_by(Plan.sort_order.asc()).all()

    @staticmethod
    def list_public() -> list[Plan]:
        return (
            Plan.query.filter_by(active=True, is_public=True).order_by(Plan.sort_order.asc()).all()
        )

    @staticmethod
    def get_by_code(code: str) -> Plan | None:
        return Plan.query.filter_by(code=code).first()

    @staticmethod
    def get_by_id(plan_id: int) -> Plan | None:
        return db.session.get(Plan, plan_id)

    @staticmethod
    def seed_defaults() -> list[Plan]:
        """Idempotent seed of the four default plans."""
        defaults = [
            {
                "code": "free",
                "name": "Free",
                "monthly_price": 0,
                "max_members": 50,
                "max_branches": 1,
                "max_users": 3,
                "is_public": True,
                "sort_order": 10,
            },
            {
                "code": "standard",
                "name": "Standard",
                "monthly_price": 150000,
                "max_members": 500,
                "max_branches": 3,
                "max_users": 20,
                "is_public": True,
                "sort_order": 20,
            },
            {
                "code": "premium",
                "name": "Premium",
                "monthly_price": 400000,
                "max_members": 2000,
                "max_branches": 10,
                "max_users": 100,
                "is_public": True,
                "sort_order": 30,
            },
            {
                "code": "enterprise",
                "name": "Enterprise",
                "monthly_price": 0,
                "max_members": 100000,
                "max_branches": 1000,
                "max_users": 10000,
                "is_public": False,
                "sort_order": 40,
            },
        ]

        created: list[Plan] = []
        for spec in defaults:
            p = Plan.query.filter_by(code=spec["code"]).first()
            if p is None:
                p = Plan(**spec)
                db.session.add(p)
            else:
                for k, v in spec.items():
                    setattr(p, k, v)
            created.append(p)
        db.session.commit()

        # Seed default features on the plans.
        default_features = {
            "free": ["core"],
            "standard": ["core", "sms"],
            "premium": ["core", "sms", "api_access", "custom_domain"],
            "enterprise": [
                "core",
                "sms",
                "api_access",
                "custom_domain",
                "on_prem",
            ],
        }
        for code, feature_codes in default_features.items():
            p = Plan.query.filter_by(code=code).first()
            if p is None:
                continue
            for fc in feature_codes:
                existing = PlanFeature.query.filter_by(plan_id=p.id, code=fc).first()
                if existing is None:
                    db.session.add(PlanFeature(plan_id=p.id, code=fc, enabled=True))
        db.session.commit()
        return created


class SubscriptionService:
    @staticmethod
    def current_for_tenant(tenant_id: int) -> Subscription | None:
        return (
            Subscription.query.filter_by(tenant_id=tenant_id, status="active")
            .order_by(desc(Subscription.started_at))
            .first()
        )

    @staticmethod
    def subscribe(
        tenant_id: int,
        plan_code: str,
        *,
        notes: str | None = None,
    ) -> Subscription:
        """Switch the tenant to the given plan.

        Cancels any active subscription, creates a new one, reconciles
        the tenant's feature flags with the new plan, and records the
        admin-supplied note.
        """
        plan = PlanService.get_by_code(plan_code)
        if plan is None:
            raise ValueError(f"Unknown plan code {plan_code!r}")

        current = SubscriptionService.current_for_tenant(tenant_id)
        if current is not None:
            current.status = "cancelled"
            current.cancelled_at = datetime.now(UTC)

        now = datetime.now(UTC)
        sub = Subscription(
            tenant_id=tenant_id,
            plan_id=plan.id,
            status="active",
            started_at=now,
            current_period_start=now,
            notes=notes,
        )
        db.session.add(sub)
        db.session.commit()

        # Align feature flags with the new plan. Pass tenant_id
        # explicitly: this method is called from the platform admin
        # context where the current tenant is not set (the admin is
        # acting across tenants), so `reconcile_with_plan` cannot
        # infer the target from the contextvar.
        FeatureService.reconcile_with_plan(plan, tenant_id=tenant_id)

        return sub

    @staticmethod
    def cancel(tenant_id: int) -> Subscription | None:
        current = SubscriptionService.current_for_tenant(tenant_id)
        if current is None:
            return None
        current.status = "cancelled"
        current.cancelled_at = datetime.now(UTC)
        db.session.commit()
        return current

    @classmethod
    def subscriber_count(cls, plan_id):
        """Number of subscriptions on the given plan.

        Discovers the Subscription model from the module's own scope
        so it does not have to know the import path. Falls back to
        the two most common import locations if the name is not in
        the module globals.
        """
        import sys

        mod = sys.modules[cls.__module__]
        Subscription = getattr(mod, "Subscription", None)

        if Subscription is None:
            try:
                from ..models import Subscription
            except ImportError:
                try:
                    from .models import Subscription
                except ImportError:
                    return 0

        # A plain `plan_id` column is the common case.
        if hasattr(Subscription, "plan_id"):
            return Subscription.query.filter_by(plan_id=plan_id).count()

        # Introspect for the FK pointing at plans.id.
        for col in Subscription.__table__.columns:
            if col.foreign_keys and any(
                fk.target_fullname == "plans.id" for fk in col.foreign_keys
            ):
                return Subscription.query.filter(getattr(Subscription, col.name) == plan_id).count()

        return 0
