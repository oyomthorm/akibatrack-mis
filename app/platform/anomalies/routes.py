"""Platform anomaly dashboard routes (ADR-0052 D6).

Read-only cross-tenant view. Acknowledge/resolve are tenant-scoped
actions per D7 -- platform admin browsing alerts must not act on
behalf of a tenant. A future platform-override workflow (behind
`platform.anomaly.manage`) would be a separate route, deferred.

These routes run without tenant context (the platform host has no
subdomain). RLS is bypassed via `set_platform_admin(True)`, which the
`_before` handler sets when it detects `role_name == "platform_admin"`.
The ORM tenant filter also steps aside for platform admins
(`_filter_by_tenant` in app/core/models/base.py), so a plain
`query()` returns cross-tenant rows.
"""

from __future__ import annotations

from flask import abort, render_template, request
from flask_login import login_required

from app.core.security.rbac import require_permission
from app.extensions import db
from app.platform.anomalies.blueprint import bp
from app.platform.tenants.models import Tenant
from app.tenants.anomalies.models import AnomalyAlert, AnomalyAlertEvent
from app.tenants.anomalies.permissions import PLATFORM_ANOMALY_READ

_ACTIVE_STATES = ("new", "acknowledged")
_ALL_STATES = ("new", "acknowledged", "resolved", "false_positive")
_SEVERITIES = ("P1", "P2", "P3")


@bp.route("/", methods=["GET"])
@login_required
@require_permission(PLATFORM_ANOMALY_READ)
def dashboard():
    state = (request.args.get("state") or "active").lower()
    severity = (request.args.get("severity") or "").upper() or None

    q = db.session.query(AnomalyAlert)
    if state == "all":
        pass
    elif state in _ALL_STATES:
        q = q.filter(AnomalyAlert.state == state)
    else:
        q = q.filter(AnomalyAlert.state.in_(_ACTIVE_STATES))

    if severity in _SEVERITIES:
        q = q.filter(AnomalyAlert.severity == severity)

    alerts = q.order_by(AnomalyAlert.triggered_at.desc()).limit(500).all()

    # Decorate with tenant name (None for system-category alerts)
    tenant_ids = {a.tenant_id for a in alerts if a.tenant_id is not None}
    tenant_names = {}
    if tenant_ids:
        rows = (
            db.session.query(Tenant.id, Tenant.name, Tenant.slug)
            .filter(Tenant.id.in_(tenant_ids))
            .all()
        )
        for tid, name, slug in rows:
            tenant_names[tid] = name or slug

    counts = {"P1": 0, "P2": 0, "P3": 0}
    for a in alerts:
        if a.state in _ACTIVE_STATES and a.severity in counts:
            counts[a.severity] += 1

    return render_template(
        "platform_anomalies/dashboard.html",
        alerts=alerts,
        tenant_names=tenant_names,
        counts=counts,
        state=state,
        severity=severity or "",
    )


@bp.route("/<int:alert_id>", methods=["GET"])
@login_required
@require_permission(PLATFORM_ANOMALY_READ)
def detail(alert_id):
    alert = db.session.query(AnomalyAlert).filter_by(id=alert_id).first()
    if alert is None:
        abort(404)

    events = (
        db.session.query(AnomalyAlertEvent)
        .filter(AnomalyAlertEvent.alert_id == alert_id)
        .order_by(AnomalyAlertEvent.event_at.asc())
        .all()
    )

    tenant_name = None
    if alert.tenant_id is not None:
        t = db.session.query(Tenant).filter_by(id=alert.tenant_id).first()
        if t is not None:
            tenant_name = t.name or t.slug

    return render_template(
        "platform_anomalies/detail.html",
        alert=alert,
        events=events,
        tenant_name=tenant_name,
    )
