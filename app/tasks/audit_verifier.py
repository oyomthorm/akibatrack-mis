"""Celery task for global audit chain verification (T13).

Runs daily on the ``batch`` queue. The verification logic lives in
``app/tenants/audit/services/audit_verifier.py``; this module is the
scheduling wrapper.

On break, logs ERROR with structured detail. No external alerting --
that belongs to the anomaly-detection deliverable, not here. For now,
the log is the alarm.
"""


def verify_audit_chain():
    """Verify the global audit hash chain.

    Returns the structured result from ``verify_global_chain()`` so
    operators can inspect it via Celery's result backend.
    """
    from flask import current_app

    from ..tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    result = verify_global_chain()

    if result["ok"]:
        if result.get("gaps"):
            current_app.logger.warning(
                "audit_verifier: chain OK with %d id-gap(s) " "(checked=%d, first=%s, last=%s)",
                len(result["gaps"]),
                result["checked"],
                result["first_id"],
                result["last_id"],
            )
        else:
            current_app.logger.info(
                "audit_verifier: chain OK (checked=%d, last_id=%s)",
                result["checked"],
                result["last_id"],
            )
    else:
        current_app.logger.error(
            "audit_verifier: CHAIN BROKEN at id=%s -- %s (checked=%d)",
            result["break_at"],
            result["reason"],
            result["checked"],
        )
        # ADR-0052 D8: dispatch a system.audit_chain_break P1 alert.
        # Wrapped in try/except and platform-admin context so a
        # regression here cannot break the verifier. The alert write
        # has tenant_id=NULL and needs is_platform_admin=true for RLS.
        try:
            from ..core.anomaly import AnomalyEngine
            from ..core.tenancy.context import (
                clear_platform_admin,
                set_platform_admin,
            )

            set_platform_admin(True)
            try:
                AnomalyEngine.on_event(
                    "system.audit_chain_break",
                    {
                        "ok": False,
                        "break_at": result.get("break_at"),
                        "reason": result.get("reason", "unknown"),
                        "checked": result.get("checked", 0),
                    },
                )
            finally:
                clear_platform_admin()
        except Exception:
            pass

    return result


def register(celery):
    """Register this module's tasks with the given Celery instance."""
    celery.task(name="app.tasks.audit_verifier.verify_audit_chain")(verify_audit_chain)
