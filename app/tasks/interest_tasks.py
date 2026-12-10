"""Celery task: daily loan interest accrual across all tenants (ADR-0053 D9).

Runs at 01:00 KLA on the ``batch`` queue. Phase 1 enumerates active/trial
tenant ids in a platform-admin context. Phase 2 iterates per tenant:
``set_tenant`` + delegate to ``accrual_service.run_accrual(as_of=today)``,
which owns the loan filter (skips suspended / zero-balance), month-end
posting, and per-day idempotency via ``Loan.last_accrued_date``.

Per-tenant failures are logged, accumulated into ``errors``, and skipped -
one bad tenant does not stall the batch.

No ``as_of`` on the scheduled signature: Beat-fired runs always use
``date.today()``. Tests pass ``as_of`` explicitly to simulate any day.
"""

from __future__ import annotations

import datetime as dt


def accrue_interest_all_tenants(as_of=None):
    """Accrue interest for every active loan in every active tenant.

    Returns:
        {
            "tenants_scanned": int,
            "total_processed": int,
            "total_posted": int,
            "errors": list[tuple[int, str]],
        }
    """
    from flask import current_app

    from ..core.tenancy.context import (
        clear_all,
        clear_tenant,
        set_platform_admin,
        set_tenant,
    )
    from ..extensions import db
    from ..platform.tenants.models import Tenant
    from ..tenants.loans.services.accrual_service import run_accrual

    if as_of is None:
        as_of = dt.date.today()

    clear_all()
    set_platform_admin(True)
    try:
        tenant_ids = [
            t.id
            for t in db.session.query(Tenant).filter(Tenant.status.in_(("active", "trial"))).all()
        ]
    finally:
        clear_all()

    total_processed = 0
    total_posted = 0
    errors = []

    for tid in tenant_ids:
        tenant = db.session.get(Tenant, tid)
        if tenant is None:
            continue
        set_tenant(tenant)
        try:
            result = run_accrual(as_of=as_of)
            db.session.commit()
            total_processed += result.processed
            total_posted += result.posted
        except Exception as exc:
            db.session.rollback()
            current_app.logger.exception(
                "accrue_interest_all_tenants: tenant %s failed (as_of=%s)",
                tid,
                as_of,
            )
            errors.append((tid, repr(exc)))
        finally:
            clear_tenant()

    current_app.logger.info(
        "accrue_interest_all_tenants: tenants=%s processed=%s posted=%s " "errors=%s as_of=%s",
        len(tenant_ids),
        total_processed,
        total_posted,
        len(errors),
        as_of,
    )
    return {
        "tenants_scanned": len(tenant_ids),
        "total_processed": total_processed,
        "total_posted": total_posted,
        "errors": errors,
    }


def register(celery):
    """Register this module's tasks with the given Celery instance."""
    celery.task(
        name="app.tasks.interest_tasks.accrue_interest_all_tenants",
    )(accrue_interest_all_tenants)
