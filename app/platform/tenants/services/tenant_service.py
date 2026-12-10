"""
Tenant lifecycle service.

Called by:
  - Platform console routes (suspend, resume)
  - Signup service (provisioning)
  - Future exit flow
"""

from datetime import UTC, datetime

from ....extensions import db
from ....signals import tenant_suspended
from ..models import Tenant


class TenantService:
    @staticmethod
    def suspend(tenant: Tenant, reason: str, by: int, notify: bool = True):
        """Suspend a tenant. Existing sessions become invalid next request."""
        if tenant.status == "suspended":
            return

        tenant.status = "suspended"
        tenant.updated_at = datetime.now(UTC)
        db.session.commit()

        tenant_suspended.send(
            tenant=tenant,
            reason=reason,
            by=by,
            notify=notify,
        )

    @staticmethod
    def activate(tenant: Tenant, reason: str = "", by: int | None = None, notify: bool = False):
        """Resume a suspended tenant."""
        if tenant.status == "active":
            return

        tenant.status = "active"
        tenant.updated_at = datetime.now(UTC)
        db.session.commit()

        from ....signals import tenant_activated

        tenant_activated.send(
            tenant=tenant,
            reason=reason,
            by=by,
            notify=notify,
        )

    @staticmethod
    def set_plan(tenant: Tenant, plan_code: str, by: int):
        """Change a tenant's plan."""
        from ...plans.services.plan_service import PlanService

        plan = PlanService.get_by_code(plan_code)
        if plan is None:
            raise ValueError(f"Unknown plan: {plan_code}")

        PlanService.change_plan(tenant, plan)
        tenant.plan = plan_code
        tenant.updated_at = datetime.now(UTC)
        db.session.commit()
