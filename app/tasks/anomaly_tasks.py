"""Celery tasks for anomaly detection (ADR-0052 D3, D6).

Two tasks, both on the ``batch`` queue:

  batch_scan_all_tenants()  -- 04:00 KLA daily. Iterates every active
                               tenant and runs the batch-trigger rules
                               under tenant_context. Per-tenant failures
                               logged, batch continues.

  daily_digest()            -- 07:00 KLA daily. Groups unacknowledged
                               alerts from the last 24h by tenant,
                               filters to opted-in users with
                               anomaly.read, sends one email per tenant.
                               Skipped if no alerts or no recipients.

Both follow the `dispatch_due_sms` context pattern:
`set_platform_admin(True)` for tenant enumeration, `tenant_context(t)`
for per-tenant rule evaluation. `batch_scan` needs tenant_context
because rules query without explicit tenant filters (relying on the
ORM's automatic filter); `daily_digest` stays in platform-admin mode
because it makes explicit tenant-filtered queries.
"""

from __future__ import annotations


def batch_scan_all_tenants():
    """Iterate active tenants; run batch-trigger rules for each."""
    from flask import current_app

    from app.core.anomaly import AnomalyEngine
    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        tenant_context,
    )
    from app.extensions import db
    from app.platform.tenants.models import Tenant

    clear_all()
    set_platform_admin(True)
    try:
        tenant_ids = [
            t.id
            for t in db.session.query(Tenant).filter(Tenant.status.in_(("active", "trial"))).all()
        ]
    finally:
        clear_all()

    scanned = 0
    errors: list[tuple[int, str]] = []
    for tid in tenant_ids:
        try:
            tenant = db.session.get(Tenant, tid)
            if tenant is None:
                continue
            with tenant_context(tenant):
                AnomalyEngine.batch_scan()
                scanned += 1
        except Exception as exc:
            db.session.rollback()
            errors.append((tid, str(exc)))

    if errors:
        current_app.logger.error("anomaly_tasks: batch_scan errors: %s", errors[:10])
    else:
        current_app.logger.info(
            "anomaly_tasks: batch_scan complete (tenants=%d, scanned=%d)",
            len(tenant_ids),
            scanned,
        )

    return {
        "tenants": len(tenant_ids),
        "scanned": scanned,
        "errors": errors,
    }


def daily_digest():
    """Send daily digest email per tenant with unacked 24h alerts."""
    from datetime import UTC, datetime, timedelta

    from flask import current_app

    from app.core.security.rbac import has_permission
    from app.core.tenancy.context import clear_all, set_platform_admin
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.anomalies.models import AnomalyAlert
    from app.tenants.identity.models import User

    clear_all()
    set_platform_admin(True)
    try:
        since = datetime.now(UTC) - timedelta(hours=24)
        tenants = db.session.query(Tenant).all()
        sent = 0
        skipped_no_alerts = 0
        skipped_no_recipients = 0
        errors: list[tuple[int, str]] = []

        for tenant in tenants:
            try:
                alerts = (
                    db.session.query(AnomalyAlert)
                    .filter(AnomalyAlert.tenant_id == tenant.id)
                    .filter(AnomalyAlert.state.in_(("new", "acknowledged")))
                    .filter(AnomalyAlert.triggered_at >= since)
                    .all()
                )
                if not alerts:
                    skipped_no_alerts += 1
                    continue

                candidates = (
                    db.session.query(User)
                    .filter(User.tenant_id == tenant.id)
                    .filter(User.active.is_(True))
                    .filter(User.email.isnot(None))
                    .filter(User.anomaly_digest_opted_in.is_(True))
                    .all()
                )
                recipients = [u for u in candidates if has_permission(u, "anomaly.read")]
                if not recipients:
                    skipped_no_recipients += 1
                    continue

                _send_digest_email(tenant, alerts, recipients)
                sent += 1
            except Exception as exc:
                db.session.rollback()
                errors.append((tenant.id, str(exc)))

        if errors:
            current_app.logger.error("anomaly_tasks: daily_digest errors: %s", errors[:10])
        else:
            current_app.logger.info(
                "anomaly_tasks: daily_digest complete "
                "(sent=%d, skipped_no_alerts=%d, skipped_no_recipients=%d)",
                sent,
                skipped_no_alerts,
                skipped_no_recipients,
            )

        return {
            "sent": sent,
            "skipped_no_alerts": skipped_no_alerts,
            "skipped_no_recipients": skipped_no_recipients,
            "errors": errors,
        }
    finally:
        clear_all()


def _send_digest_email(tenant, alerts, recipients):
    """Send one digest email. Never raises; logs on failure."""
    from flask import current_app, render_template
    from flask_mail import Message

    from app.extensions import mail

    p1 = sum(1 for a in alerts if a.severity == "P1")
    p2 = sum(1 for a in alerts if a.severity == "P2")
    p3 = sum(1 for a in alerts if a.severity == "P3")

    base_domain = current_app.config.get("BASE_DOMAIN", "localhost")
    scheme = current_app.config.get("PREFERRED_URL_SCHEME", "https")
    dashboard_url = f"{scheme}://{tenant.slug}.{base_domain}/admin/anomalies"

    tenant_name = tenant.name or tenant.slug
    context = {
        "tenant": tenant,
        "tenant_name": tenant_name,
        "dashboard_url": dashboard_url,
        "total_count": len(alerts),
        "p1_count": p1,
        "p2_count": p2,
        "p3_count": p3,
    }

    try:
        html = render_template("emails/anomaly_digest.html", **context)
        text = render_template("emails/anomaly_digest.txt", **context)
    except Exception:
        current_app.logger.exception("anomaly_tasks: digest render failed tenant=%s", tenant.id)
        return

    subject = f"[{tenant_name}] Anomaly digest \u2014 {len(alerts)} new alert(s)"
    msg = Message(
        subject=subject,
        recipients=[r.email for r in recipients],
        html=html,
        body=text,
    )
    try:
        mail.send(msg)
    except Exception:
        current_app.logger.exception("anomaly_tasks: digest send failed tenant=%s", tenant.id)


def register(celery):
    """Register this module's tasks with the given Celery instance."""
    celery.task(name="app.tasks.anomaly_tasks.batch_scan_all_tenants")(batch_scan_all_tenants)
    celery.task(name="app.tasks.anomaly_tasks.daily_digest")(daily_digest)
