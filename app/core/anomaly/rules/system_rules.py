"""System-category anomaly rules (ADR-0052 D8).

Three rules:

  system.audit_chain_break  (P1, event)  -- chain integrity breach
  system.celery_tenant_mismatch (P1, event) -- cross-tenant write attempt
  system.stale_acknowledgment (P3, batch) -- 30d+ acknowledged alerts

Wiring:
  - verify_audit_chain (app/tasks/audit_verifier.py) dispatches
    system.audit_chain_break directly via AnomalyEngine.on_event on
    break. The task wraps the dispatch in set_platform_admin(True) so
    the tenant_id=NULL alert write passes RLS.
  - _collect_tenant_mismatches (app/core/security/audit.py) queues
    system.celery_tenant_mismatch on any write whose explicit
    tenant_id disagrees with the contextvar. Dispatched on
    after_flush (success) AND after_rollback (RLS block) so the
    alert survives the rollback -- otherwise the attempted attack
    would erase its own trail. Tenant attribution is the CONTEXTVAR
    tenant, so the write succeeds without elevation.
  - system.stale_acknowledgment runs from the daily batch task.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..registry import register_rule
from ..types import AlertContext, AlertDraft

_STALE_ACK_DAYS = 30


@register_rule("system.audit_chain_break", "system", "P1", "event")
def system_audit_chain_break(ctx: AlertContext):
    """Fires when verify_global_chain() returns ok=False."""
    payload = ctx.payload or {}
    if payload.get("ok", True):
        return None
    break_at = payload.get("break_at")
    reason = payload.get("reason", "unknown")
    checked = payload.get("checked", 0)
    return AlertDraft(
        rule_id="system.audit_chain_break",
        tenant_id=None,  # global chain; platform-scope alert (R4)
        category="system",
        severity="P1",
        summary=f"Audit chain broken at id={break_at}: {reason}",
        detail={
            "break_at": break_at,
            "reason": reason,
            "checked": checked,
        },
        dedupe_key="system.audit_chain_break",
    )


@register_rule("system.celery_tenant_mismatch", "system", "P1", "event")
def system_celery_tenant_mismatch(ctx: AlertContext):
    """Write with explicit tenant_id != contextvar tenant_id."""
    payload = ctx.payload or {}
    expected = payload.get("expected_tenant_id")
    actual = payload.get("actual_tenant_id")
    if expected is None or actual is None or expected == actual:
        return None
    table = payload.get("table")
    return AlertDraft(
        rule_id="system.celery_tenant_mismatch",
        tenant_id=expected,  # attribute to violating-context tenant
        category="system",
        severity="P1",
        summary=(
            f"Tenant mismatch: writing {table} with tenant_id={actual} "
            f"under contextvar tenant_id={expected}"
        ),
        detail={
            "expected_tenant_id": expected,
            "actual_tenant_id": actual,
            "table": table,
        },
        dedupe_key=(
            f"system.celery_tenant_mismatch:table={table}:" f"expected={expected}:actual={actual}"
        ),
        entity_type=table,
    )


@register_rule("system.stale_acknowledgment", "system", "P3", "batch")
def system_stale_acknowledgment(ctx: AlertContext):
    """Alerts acknowledged 30+ days ago with no resolution."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.anomalies.models import AnomalyAlert

    cutoff = datetime.now(UTC) - timedelta(days=_STALE_ACK_DAYS)
    rows = (
        sess.query(AnomalyAlert)
        .filter(AnomalyAlert.state == "acknowledged")
        .filter(AnomalyAlert.acknowledged_at < cutoff)
        .all()
    )
    if not rows:
        return None

    oldest = min(r.acknowledged_at for r in rows)
    return AlertDraft(
        rule_id="system.stale_acknowledgment",
        tenant_id=ctx.tenant_id,
        category="system",
        severity="P3",
        summary=(f"{len(rows)} alerts acknowledged 30+ days ago " f"without resolution"),
        detail={
            "stale_count": len(rows),
            "oldest_acknowledged_at": oldest.isoformat(),
            "alert_ids": [r.id for r in rows[:20]],
            "threshold_days": _STALE_ACK_DAYS,
        },
        dedupe_key=f"system.stale_acknowledgment:tenant={ctx.tenant_id}",
        entity_type="anomaly_alert",
    )
