"""Celery task: weekly governance term expiry scan across all tenants
(ADR-0057 D6, Phase 10.3a Session 3).

Runs Sunday 08:00 KLA on the ``batch`` queue. Phase 1 enumerates
active/trial tenant ids in a platform-admin context. Phase 2 iterates
per tenant: ``set_tenant`` + bulk UPDATE any governance_members row
whose ``term_end`` has passed while status is still ACTIVE. Rows flip
to status='EXPIRED' (D6); operational access is NOT revoked --
the SACCO's AGM or Board resolves the next appointment.

Per-tenant failures are logged, accumulated into ``errors``, and skipped.

No ``as_of`` on the scheduled signature: Beat-fired runs always use
``date.today()``. Tests pass ``as_of`` explicitly to simulate any date.

Audit emission: governance_members is not in AUDITED_TABLES (D15), so the
task emits per-member ``governance.expired`` events via ``emit_audit_event``
with ``actor_user_id=None`` (system event per D15). Each row write and its
audit row share the per-tenant commit; rollback-on-exception is unchanged.
"""

from __future__ import annotations

import datetime as dt


def expire_governance_terms_all_tenants(as_of=None):
    """Mark ACTIVE governance terms past term_end as EXPIRED.

    Returns:
        {
            "tenants_scanned": int,
            "total_expired": int,
            "errors": list[tuple[int, str]],
        }
    """
    from flask import current_app

    from ..core.security.audit import emit_audit_event
    from ..core.tenancy.context import (
        clear_all,
        clear_tenant,
        set_platform_admin,
        set_tenant,
    )
    from ..extensions import db
    from ..platform.tenants.models import Tenant
    from ..tenants.governance.models import GovernanceMember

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

    total_expired = 0
    errors = []

    for tid in tenant_ids:
        tenant = db.session.get(Tenant, tid)
        if tenant is None:
            continue
        set_tenant(tenant)
        try:
            expired_rows = (
                db.session.query(GovernanceMember)
                .filter(
                    GovernanceMember.tenant_id == tid,
                    GovernanceMember.status == "ACTIVE",
                    GovernanceMember.term_end.isnot(None),
                    GovernanceMember.term_end < as_of,
                )
                .all()
            )
            now = dt.datetime.now(dt.UTC)
            as_of_str = str(as_of)
            for row in expired_rows:
                row.status = "EXPIRED"
                row.updated_at = now
                emit_audit_event(
                    action="update",
                    entity="governance_member",
                    entity_id=row.id,
                    old_value={"status": "ACTIVE"},
                    new_value={
                        "status": "EXPIRED",
                        "expired_at": now.isoformat(),
                        "as_of": as_of_str,
                    },
                    actor_user_id=None,
                )
            db.session.commit()
            total_expired += len(expired_rows)
        except Exception as exc:
            db.session.rollback()
            current_app.logger.exception(
                "expire_governance_terms_all_tenants: tenant %s failed " "(as_of=%s)",
                tid,
                as_of,
            )
            errors.append((tid, repr(exc)))
        finally:
            clear_tenant()

    current_app.logger.info(
        "expire_governance_terms_all_tenants: tenants=%s expired=%s " "errors=%s as_of=%s",
        len(tenant_ids),
        total_expired,
        len(errors),
        as_of,
    )
    return {
        "tenants_scanned": len(tenant_ids),
        "total_expired": total_expired,
        "errors": errors,
    }


def register(celery):
    """Register this module's tasks with the given Celery instance."""
    celery.task(
        name="app.tasks.governance_tasks.expire_governance_terms_all_tenants",
    )(expire_governance_terms_all_tenants)
