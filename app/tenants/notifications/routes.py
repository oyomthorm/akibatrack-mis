"""Notifications admin routes (Phase 7.4c).

    GET  /notifications/log              - paginated delivery log
    GET  /notifications/usage            - current-month quota + history
    GET  /notifications/preferences      - member selector
    POST /notifications/preferences      - save opt-in for selected member

Read-only except preferences POST. No writes to the SMS pipeline; this
is admin oversight.
"""

import datetime as dt

from flask import (
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from ...core.security.rbac import require_permission
from ...core.tenancy.context import get_tenant_id
from ...extensions import db
from ...platform.tenants.models import Tenant
from ..members.models import Member
from .blueprint import bp
from .models import NotificationPreference, SmsOutbox, SmsUsage
from .permissions import NOTIFICATION_MANAGE_OPT_IN, NOTIFICATION_VIEW_LOG

_OPTIONAL_EVENTS = (("meeting_reminder", "Meeting reminders"),)
_CRITICAL_EVENTS = (
    ("loan_approved", "Loan approved / disbursed"),
    ("fine_applied", "Fine applied"),
    ("shareout_computed", "Share-out computed"),
)
_ALL_STATUSES = (
    "pending",
    "sending",
    "sent",
    "failed",
    "dead_letter",
    "quota_exceeded",
    "feature_disabled",
    "skipped_opt_out",
)


@bp.route("/log")
@login_required
@require_permission(NOTIFICATION_VIEW_LOG)
def delivery_log():
    """Paginated SmsOutbox listing with status / template filters."""
    page = max(1, int(request.args.get("page", 1) or 1))
    per_page = min(200, max(10, int(request.args.get("per_page", 50) or 50)))
    status = (request.args.get("status") or "").strip() or None
    template_code = (request.args.get("template_code") or "").strip() or None

    q = SmsOutbox.query.order_by(SmsOutbox.created_at.desc())
    if status:
        q = q.filter_by(status=status)
    if template_code:
        q = q.filter_by(template_code=template_code)
    pagination = q.paginate(page=page, per_page=per_page, error_out=False)

    template_codes = sorted(
        r[0] for r in db.session.query(SmsOutbox.template_code).distinct().all() if r[0]
    )

    return render_template(
        "notifications/delivery_log.html",
        pagination=pagination,
        status=status,
        template_code=template_code,
        statuses=_ALL_STATUSES,
        template_codes=template_codes,
    )


@bp.route("/usage")
@login_required
@require_permission(NOTIFICATION_VIEW_LOG)
def usage():
    """Current-month quota, counts, cost; plus last 6 months history."""
    today = dt.date.today()
    period = dt.date(today.year, today.month, 1)

    row = SmsUsage.query.filter_by(period=period).first()
    tenant = None
    tid = get_tenant_id()
    if tid:
        tenant = db.session.get(Tenant, tid)
    plan = (tenant.plan if tenant else "free") or "free"
    cap = current_app.config.get("SMS_QUOTA_BY_PLAN", {}).get(plan, 50)

    sent = row.sent_count if row else 0
    failed = row.failed_count if row else 0
    used = sent + failed
    cost = row.cost_ugx if row else 0

    history = SmsUsage.query.order_by(SmsUsage.period.desc()).limit(6).all()

    return render_template(
        "notifications/usage.html",
        period=period,
        plan=plan,
        cap=cap,
        sent=sent,
        failed=failed,
        used=used,
        cost_ugx=cost,
        history=history,
    )


@bp.route("/preferences", methods=["GET", "POST"])
@login_required
@require_permission(NOTIFICATION_MANAGE_OPT_IN)
def preferences():
    """Per-member opt-in editor. Officer selects member via dropdown."""
    member_id_raw = (request.args.get("member_id") or request.form.get("member_id") or "").strip()
    member_id = int(member_id_raw) if member_id_raw.isdigit() else None

    members = Member.query.order_by(
        Member.first_name.asc(),
        Member.last_name.asc(),
    ).all()
    selected_member = db.session.get(Member, member_id) if member_id else None

    if request.method == "POST" and selected_member:
        for event_code, _label in _OPTIONAL_EVENTS:
            opted_in = request.form.get(f"opt_in_{event_code}") == "on"
            pref = NotificationPreference.query.filter_by(
                member_id=selected_member.id,
                channel="sms",
                event_code=event_code,
            ).first()
            if pref is None:
                pref = NotificationPreference(
                    tenant_id=get_tenant_id(),
                    member_id=selected_member.id,
                    channel="sms",
                    event_code=event_code,
                    opted_in=opted_in,
                    source="officer",
                    actor_user_id=getattr(current_user, "id", None),
                )
                db.session.add(pref)
            else:
                pref.opted_in = opted_in
                pref.source = "officer"
                pref.actor_user_id = getattr(current_user, "id", None)
            if opted_in:
                pref.opted_in_at = dt.datetime.utcnow()
                pref.opted_out_at = None
            else:
                pref.opted_out_at = dt.datetime.utcnow()
        db.session.commit()
        flash("Preferences saved.", "success")
        return redirect(url_for("notifications.preferences", member_id=selected_member.id))

    current_prefs = {}
    if selected_member:
        for event_code, _label in _OPTIONAL_EVENTS:
            pref = NotificationPreference.query.filter_by(
                member_id=selected_member.id,
                channel="sms",
                event_code=event_code,
            ).first()
            # Default opt-in when no explicit row exists (per ADR-0049).
            current_prefs[event_code] = pref.opted_in if pref else True

    return render_template(
        "notifications/preferences.html",
        members=members,
        selected_member=selected_member,
        optional_events=_OPTIONAL_EVENTS,
        critical_events=_CRITICAL_EVENTS,
        current_prefs=current_prefs,
    )
