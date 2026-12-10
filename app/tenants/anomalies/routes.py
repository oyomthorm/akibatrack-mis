"""Anomaly dashboard routes (ADR-0052 D6, D7).

All routes live under the `anomalies` blueprint at `/admin/anomalies`.
Reads are gated by `anomaly.read`; the three POST transitions are gated
by `anomaly.manage`. `require_permission` aborts 403 on denial.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.core.security.rbac import require_permission
from app.extensions import db
from app.tenants.anomalies.blueprint import bp
from app.tenants.anomalies.models import AnomalyAlert, AnomalyAlertEvent
from app.tenants.anomalies.permissions import ANOMALY_MANAGE, ANOMALY_READ

_ACTIVE_STATES = ("new", "acknowledged")
_ALL_STATES = ("new", "acknowledged", "resolved", "false_positive")
_SEVERITIES = ("P1", "P2", "P3")
_RESOLUTION_CATEGORIES = ("confirmed", "mitigated", "escalated")


@bp.route("/", methods=["GET"])
@login_required
@require_permission(ANOMALY_READ)
def dashboard():
    state = (request.args.get("state") or "active").lower()
    severity = (request.args.get("severity") or "").upper() or None

    q = db.session.query(AnomalyAlert)
    if state == "all":
        pass
    elif state in _ALL_STATES:
        q = q.filter(AnomalyAlert.state == state)
    else:
        # default "active" = new + acknowledged (excludes resolved/false_positive)
        q = q.filter(AnomalyAlert.state.in_(_ACTIVE_STATES))

    if severity in _SEVERITIES:
        q = q.filter(AnomalyAlert.severity == severity)

    alerts = q.order_by(AnomalyAlert.triggered_at.desc()).all()

    counts = {"P1": 0, "P2": 0, "P3": 0}
    for a in alerts:
        if a.state in _ACTIVE_STATES and a.severity in counts:
            counts[a.severity] += 1

    return render_template(
        "anomalies/dashboard.html",
        alerts=alerts,
        counts=counts,
        state=state,
        severity=severity or "",
    )


@bp.route("/<int:alert_id>", methods=["GET"])
@login_required
@require_permission(ANOMALY_READ)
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
    return render_template(
        "anomalies/detail.html",
        alert=alert,
        events=events,
        resolution_categories=_RESOLUTION_CATEGORIES,
    )


@bp.route("/<int:alert_id>/acknowledge", methods=["POST"])
@login_required
@require_permission(ANOMALY_MANAGE)
def acknowledge(alert_id):
    alert = db.session.query(AnomalyAlert).filter_by(id=alert_id).first()
    if alert is None:
        abort(404)

    if alert.state == "acknowledged":
        flash("Alert is already acknowledged.", "info")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))
    if alert.state != "new":
        abort(400, description=f"Cannot acknowledge alert in state {alert.state!r}.")

    note = (request.form.get("note") or "").strip()
    if not note:
        flash("A note is required to acknowledge.", "error")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))

    now = datetime.now(UTC)
    alert.state = "acknowledged"
    alert.acknowledged_by_user_id = current_user.id
    alert.acknowledged_at = now
    db.session.add(
        AnomalyAlertEvent(
            tenant_id=alert.tenant_id,
            alert_id=alert.id,
            event_kind="acknowledged",
            actor_user_id=current_user.id,
            event_at=now,
            note=note,
        )
    )
    db.session.commit()
    flash("Alert acknowledged.", "success")
    return redirect(url_for("anomalies.detail", alert_id=alert_id))


@bp.route("/<int:alert_id>/resolve", methods=["POST"])
@login_required
@require_permission(ANOMALY_MANAGE)
def resolve(alert_id):
    alert = db.session.query(AnomalyAlert).filter_by(id=alert_id).first()
    if alert is None:
        abort(404)

    if alert.state == "resolved":
        flash("Alert is already resolved.", "info")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))
    if alert.state != "acknowledged":
        abort(
            400,
            description=(
                f"Cannot resolve alert in state {alert.state!r}; " "must be acknowledged first."
            ),
        )

    category = (request.form.get("resolution_category") or "").strip()
    note = (request.form.get("note") or "").strip()
    if category not in _RESOLUTION_CATEGORIES:
        flash("Resolution category is required.", "error")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))
    if not note:
        flash("A note is required to resolve.", "error")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))

    now = datetime.now(UTC)
    alert.state = "resolved"
    alert.resolved_by_user_id = current_user.id
    alert.resolved_at = now
    alert.resolution_reason = note
    db.session.add(
        AnomalyAlertEvent(
            tenant_id=alert.tenant_id,
            alert_id=alert.id,
            event_kind="resolved",
            actor_user_id=current_user.id,
            event_at=now,
            note=note,
            resolution_category=category,
        )
    )
    db.session.commit()
    flash("Alert resolved.", "success")
    return redirect(url_for("anomalies.detail", alert_id=alert_id))


@bp.route("/<int:alert_id>/false-positive", methods=["POST"])
@login_required
@require_permission(ANOMALY_MANAGE)
def false_positive(alert_id):
    alert = db.session.query(AnomalyAlert).filter_by(id=alert_id).first()
    if alert is None:
        abort(404)

    if alert.state == "false_positive":
        flash("Alert is already marked false-positive.", "info")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))
    if alert.state != "new":
        abort(
            400,
            description=(
                f"Cannot mark false-positive in state {alert.state!r}; " "only new alerts."
            ),
        )

    note = (request.form.get("note") or "").strip()
    if not note:
        flash("A note is required to mark false-positive.", "error")
        return redirect(url_for("anomalies.detail", alert_id=alert_id))

    now = datetime.now(UTC)
    alert.state = "false_positive"
    alert.acknowledged_by_user_id = current_user.id
    alert.acknowledged_at = now
    db.session.add(
        AnomalyAlertEvent(
            tenant_id=alert.tenant_id,
            alert_id=alert.id,
            event_kind="false_positive",
            actor_user_id=current_user.id,
            event_at=now,
            note=note,
        )
    )
    db.session.commit()
    flash("Alert marked false-positive.", "success")
    return redirect(url_for("anomalies.detail", alert_id=alert_id))
