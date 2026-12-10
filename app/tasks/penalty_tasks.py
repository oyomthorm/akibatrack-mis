"""Celery task: daily loan penalty accrual across all tenants (ADR-0053 D9).

Runs at 01:30 KLA on the ``batch`` queue (after ``accrue_interest_all_tenants``).
Same shape as ``interest_tasks``: phase-1 platform-admin tenant enumeration,
phase-2 per-tenant delegation to
``penalty_service.run_penalty_accrual(as_of=today)``, which owns DPD
computation, status transitions (active <-> in_arrears), grace period,
lifetime cap, month-end posting, and idempotency via
``Loan.last_penalty_date``.

Per-tenant failures are logged, accumulated into ``errors``, and skipped.
"""

from __future__ import annotations

import datetime as dt


def apply_penalties_all_tenants(as_of=None):
    """Accrue penalties for every active loan in every active tenant.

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
    from ..tenants.loans.services.penalty_service import run_penalty_accrual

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
            result = run_penalty_accrual(as_of=as_of)
            db.session.commit()
            total_processed += result.processed
            total_posted += result.posted
        except Exception as exc:
            db.session.rollback()
            current_app.logger.exception(
                "apply_penalties_all_tenants: tenant %s failed (as_of=%s)",
                tid,
                as_of,
            )
            errors.append((tid, repr(exc)))
        finally:
            clear_tenant()

    current_app.logger.info(
        "apply_penalties_all_tenants: tenants=%s processed=%s posted=%s " "errors=%s as_of=%s",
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
        name="app.tasks.penalty_tasks.apply_penalties_all_tenants",
    )(apply_penalties_all_tenants)
