"""
Admin service.

Tenant list, metrics, and lifecycle actions for the platform admin
console.

**RLS note:** this service is intended to run in a *platform admin
context*, i.e. with no resolved tenant (``app.current_tenant`` unset or
empty). The RLS policy for tenant-scoped tables treats an unset/empty
tenant as "platform-wide scope — no filter". See ADR-0018.

When running in a normal tenant context (a tenant admin, a teller),
this service still works but returns only rows visible under that
tenant's RLS policy. That's the correct behaviour: a tenant admin
viewing the admin console (which they can't, per RBAC) would see only
their own tenant.

Public functions
----------------

- :func:`platform_metrics` — counts, MRR estimate, active issues
- :func:`list_tenants` — filtered, paginated list with light metrics
- :func:`get_tenant_detail` — full record + subscription + recent activity
- :func:`suspend_tenant` — set status, reason, emit signal
- :func:`activate_tenant` — reverse suspension
- :func:`exit_tenant` — terminal state, emit signal
- :func:`change_tenant_plan` — delegate to SubscriptionService
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select

from ....core.utils.dates import utcnow
from ....extensions import db
from ....signals import (
    tenant_activated,
    tenant_exited,
    tenant_suspended,
)
from ....tenants.identity.models import User
from ...plans.models import Plan, Subscription
from ...plans.services.plan_service import (
    PlanService,
    SubscriptionService,
)
from ...tenants.models import Tenant

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class AdminServiceError(Exception):
    """Raised when an admin action cannot be performed.

    ``code`` is a stable string for the route to branch on.
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


# ---------------------------------------------------------------------------
# Data classes for the console
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlatformMetrics:
    """Aggregate counts for the admin landing page."""

    total_tenants: int
    by_status: dict[str, int] = field(default_factory=dict)
    active_subscriptions: int = 0
    mrr_estimate: Decimal = Decimal("0.00")
    new_tenants_last_30d: int = 0


@dataclass(frozen=True)
class TenantSummary:
    """One row in the tenant list."""

    id: int
    slug: str
    name: str
    edition: str
    status: str
    created_at: object  # datetime
    plan_code: str | None
    subscription_status: str | None
    user_count: int


@dataclass(frozen=True)
class TenantDetail:
    """Full detail page payload."""

    tenant: Tenant
    subscription: Subscription | None
    plan: Plan | None
    user_count: int
    member_count_placeholder: int  # 0 until Phase 2
    recent_activity_placeholder: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def platform_metrics() -> PlatformMetrics:
    """Aggregate counts for the admin landing page.

    Runs a small set of GROUP BY queries. No RLS bypass needed: the
    `tenants` table has no RLS, and `subscriptions` is visible in the
    platform admin context (see ADR-0018).
    """
    # Total tenants
    total = db.session.scalar(select(func.count(Tenant.id))) or 0

    # Breakdown by status
    rows = db.session.execute(
        select(Tenant.status, func.count(Tenant.id)).group_by(Tenant.status)
    ).all()
    by_status = {status: int(count) for status, count in rows}

    # Active subscriptions
    active_subs = (
        db.session.scalar(
            select(func.count(Subscription.id)).where(Subscription.status == "active")
        )
        or 0
    )

    # MRR estimate: sum of the active plans' monthly prices
    mrr_row = db.session.execute(
        select(func.coalesce(func.sum(Plan.monthly_price), 0))
        .select_from(Subscription)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.status == "active")
    ).scalar()
    mrr = Decimal(str(mrr_row)) if mrr_row is not None else Decimal("0.00")

    # New tenants in the last 30 days
    cutoff = utcnow() - timedelta(days=30)
    new_30d = (
        db.session.scalar(select(func.count(Tenant.id)).where(Tenant.created_at >= cutoff)) or 0
    )

    return PlatformMetrics(
        total_tenants=int(total),
        by_status=by_status,
        active_subscriptions=int(active_subs),
        mrr_estimate=mrr,
        new_tenants_last_30d=int(new_30d),
    )


# ---------------------------------------------------------------------------
# Tenant list
# ---------------------------------------------------------------------------


def list_tenants(
    *,
    status: str | None = None,
    plan_code: str | None = None,
    edition: str | None = None,
    q: str | None = None,
    limit: int = 200,
) -> list[TenantSummary]:
    """Return a filtered list of tenants.

    ``q`` matches against ``slug`` or ``name`` (case-insensitive
    substring). Other filters are exact matches.
    """
    stmt = select(Tenant).order_by(Tenant.created_at.desc()).limit(limit)

    if status:
        stmt = stmt.where(Tenant.status == status)
    if edition:
        stmt = stmt.where(Tenant.edition == edition)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Tenant.slug).like(like),
                func.lower(Tenant.name).like(like),
            )
        )

    tenants = db.session.scalars(stmt).all()

    # For each tenant, fetch the active subscription and user count.
    # Small N (page size ≤ 200); a single grouped query per field keeps
    # it simple. Later, replace with a window function or a materialized view.
    summaries: list[TenantSummary] = []
    for t in tenants:
        sub = db.session.scalar(
            select(Subscription)
            .where(Subscription.tenant_id == t.id)
            .order_by(Subscription.started_at.desc())
            .limit(1)
        )
        # `plan_code` comes from the subscription's plan.
        plan = sub.plan if sub else None
        if plan_code and (plan is None or plan.code != plan_code):
            continue

        user_count = (
            db.session.scalar(select(func.count(User.id)).where(User.tenant_id == t.id)) or 0
        )

        summaries.append(
            TenantSummary(
                id=t.id,
                slug=t.slug,
                name=t.name,
                edition=t.edition,
                status=t.status,
                created_at=t.created_at,
                plan_code=plan.code if plan else None,
                subscription_status=sub.status if sub else None,
                user_count=int(user_count),
            )
        )

    return summaries


# ---------------------------------------------------------------------------
# Tenant detail
# ---------------------------------------------------------------------------


def get_tenant_detail(tenant_id: int) -> TenantDetail:
    """Fetch a tenant with its active subscription and light metrics."""
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise AdminServiceError("not_found", f"Tenant {tenant_id} does not exist.")

    sub = db.session.scalar(
        select(Subscription)
        .where(Subscription.tenant_id == tenant.id)
        .order_by(Subscription.started_at.desc())
        .limit(1)
    )
    plan = sub.plan if sub else None

    user_count = (
        db.session.scalar(select(func.count(User.id)).where(User.tenant_id == tenant.id)) or 0
    )

    return TenantDetail(
        tenant=tenant,
        subscription=sub,
        plan=plan,
        user_count=int(user_count),
        # Members and audit are Phase 2 / Phase 1 Part 10 respectively.
        member_count_placeholder=0,
        recent_activity_placeholder=[],
    )


# ---------------------------------------------------------------------------
# Lifecycle actions
# ---------------------------------------------------------------------------


def suspend_tenant(tenant_id: int, reason: str, actor) -> Tenant:
    """Suspend a tenant. Keeps data; blocks logins.

    Emits ``tenant.suspended`` with the reason. The audit listener
    writes the row on flush — no manual audit call.
    """
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise AdminServiceError("not_found")

    if tenant.status == "suspended":
        raise AdminServiceError("already_suspended")
    if tenant.status == "exited":
        raise AdminServiceError("already_exited")

    tenant.status = "suspended"
    db.session.flush()

    tenant_suspended.send(
        tenant=tenant,
        reason=reason,
        by=getattr(actor, "id", None),
    )
    return tenant


def activate_tenant(tenant_id: int, actor) -> Tenant:
    """Reactivate a suspended tenant."""
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise AdminServiceError("not_found")

    if tenant.status not in {"suspended", "trial"}:
        raise AdminServiceError("not_suspended")

    tenant.status = "active"
    db.session.flush()

    tenant_activated.send(tenant=tenant, by=getattr(actor, "id", None))
    return tenant


def exit_tenant(tenant_id: int, reason: str, actor) -> Tenant:
    """Mark a tenant as exited. Terminal state.

    The tenant's data is retained per the retention policy but the
    tenant is no longer served. The reason is attached to the audit
    row; it is also passed through the signal for downstream handlers.
    """
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise AdminServiceError("not_found")

    if tenant.status == "exited":
        raise AdminServiceError("already_exited")

    tenant.status = "exited"
    db.session.flush()

    tenant_exited.send(
        tenant=tenant,
        reason=reason,
        by=getattr(actor, "id", None),
    )
    return tenant


# ---------------------------------------------------------------------------
# Plan change
# ---------------------------------------------------------------------------


def change_tenant_plan(
    tenant_id: int,
    plan_code: str,
    note: str | None,
    actor,
) -> Subscription:
    """Change a tenant's subscription to a new plan.

    Delegates to ``SubscriptionService.subscribe()``, which cancels
    the prior active subscription and inserts a new active one in a
    single transaction. The audit listener picks up the change.
    """
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise AdminServiceError("not_found")

    plan = PlanService.get_by_code(plan_code)
    if plan is None or not plan.active:
        raise AdminServiceError("invalid_plan", f"Plan {plan_code!r} is not active.")

    try:
        sub = SubscriptionService.subscribe(
            tenant_id=tenant.id,
            plan_code=plan_code,
            notes=note,
        )
    except Exception as e:  # SubscriptionService raises ValueError on unknown code
        raise AdminServiceError("plan_change_failed", str(e)) from e

    return sub


# ---------------------------------------------------------------------------
# Convenience: is this a platform admin context?
# ---------------------------------------------------------------------------


def in_platform_admin_context() -> bool:
    """True when running with no resolved tenant.

    Used by templates to decide whether to show the admin nav; also
    used in the RLS policy shape (NULL/empty = platform-wide scope).
    """
    from ....core.tenancy.context import get_tenant_id

    return get_tenant_id() is None
