"""Celery tasks for the notification pipeline (Phase 7.3 + 7.4b.2 + 7.4e).

Three tasks:
  deliver_sms(outbox_id)          - deliver one outbox row
  dispatch_due_sms()              - poll sms_outbox for due rows, dispatch
  dispatch_meeting_reminders()    - scan for tomorrow's meetings, enqueue

dispatch_due_sms scans cross-tenant in a single query under
platform_admin context (Phase 7.4e + migration 0049 added the
platform_admin branch to sms_outbox's RLS policy).

dispatch_meeting_reminders still iterates per-tenant because it also
needs Member rows (from migration 0012), which is outside the Phase 6/7
table set covered by migration 0049. Cross-tenant Member scan would
require a separate RLS audit; the per-tenant loop is correct if not
optimal. See ADR-0049 R2.

Tasks are plain functions; `register(celery)` wires them in by name.
"""

import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy import select, text


def deliver_sms(outbox_id):
    """Deliver one sms_outbox row.

    Delegates to SmsService.send() which owns the delivery transaction.
    A missing row raises SmsError (permanent failure - Celery will retry
    then give up; acceptable for the rare race where a row is deleted
    between dispatch and delivery).
    """
    from flask import current_app

    from ..tenants.notifications.services.sms_service import SmsService

    current_app.logger.info(
        "deliver_sms starting outbox_id=%s",
        outbox_id,
    )
    result = SmsService.send(outbox_id)
    current_app.logger.info(
        "deliver_sms finished outbox_id=%s status=%s",
        outbox_id,
        result.get("status"),
    )
    return result


def _active_tenant_ids():
    """Tenant IDs eligible for SMS scans: active + trial.

    Plan-based feature flag gates the actual send. Excluding trial here
    would stall messages for trial tenants on a standard/premium plan.
    Used by dispatch_meeting_reminders, which still iterates per tenant.
    """
    from ..platform.tenants.models import Tenant

    return [t.id for t in Tenant.query.filter(Tenant.status.in_(("active", "trial"))).all()]


def dispatch_due_sms(dispatcher=None, limit=500):
    """Scan sms_outbox for due rows and dispatch deliver_sms for each.

    Runs every 60s via Celery Beat on the "notify" queue. Phase 7.4e
    flattened this from a per-tenant loop into one cross-tenant query:
    the migration 0049 policy rewrite on sms_outbox gives platform_admin
    visibility across tenants, and a single SKIP LOCKED query is both
    simpler and cheaper.

    `dispatcher` defaults to deliver_sms.delay (real Celery). Tests pass
    a callable to avoid Celery.

    Returns: {"dispatched": int}
    """
    from flask import current_app

    from ..core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
    )
    from ..extensions import db
    from ..tenants.notifications.models import SmsOutbox

    if dispatcher is None:
        dispatcher = deliver_sms.delay

    now = dt.datetime.utcnow()

    set_platform_admin(True)
    try:
        stmt = (
            select(SmsOutbox)
            .where(SmsOutbox.status == "pending")
            .where(SmsOutbox.scheduled_for <= now)
            .order_by(SmsOutbox.scheduled_for.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = db.session.execute(stmt).scalars().all()

        total_dispatched = 0
        for row in rows:
            dispatcher(row.id, __tenant_id__=row.tenant_id)
            total_dispatched += 1

        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("dispatch_due_sms: scan failed")
        raise
    finally:
        clear_platform_admin()

    current_app.logger.info(
        "dispatch_due_sms: dispatched=%s",
        total_dispatched,
    )
    return {"dispatched": total_dispatched}


def dispatch_meeting_reminders(limit_per_tenant=100):
    """Scan for meetings scheduled tomorrow and enqueue reminders.

    Runs daily at 06:00 Africa/Kampala via Beat. Iterates per tenant
    because it queries GroupAttendance -> Member, and Member lives in
    migration 0012 (outside the Phase 6/7 table set covered by 0049).
    Cross-tenant Member scan would require a separate RLS audit.

    Recipients: prior-meeting attendees in the same cycle if any exist,
    else all tenant members (first-meeting fallback).

    Dedupe key meeting_reminder:<meeting_id>:<member_id> prevents
    double-reminders on Beat re-fire or manual invocation.

    Returns: {"enqueued": int, "meetings_scanned": int, "tenants_scanned": int}
    """
    from flask import current_app

    from ..core.tenancy.context import clear_tenant, set_tenant
    from ..extensions import db
    from ..platform.tenants.models import Tenant
    from ..tenants.group.models import GroupAttendance, GroupMeeting
    from ..tenants.members.models import Member
    from ..tenants.notifications.models import SmsOutbox
    from ..tenants.notifications.services.sms_service import SmsService

    # KLA wall clock: task runs at 06:00 Africa/Kampala (see docstring).
    # "Tomorrow" means KLA tomorrow, not UTC tomorrow. At KLA 06:00 they
    # coincide; at any other hour they diverge by a day. Naive scheduled_at
    # is compared against a KLA-wall-clock window to match the schedule
    # convention (see CycleService.start meeting generation).
    _kla = ZoneInfo("Africa/Kampala")
    now_kla = dt.datetime.now(_kla)
    tomorrow_start = dt.datetime.combine(
        (now_kla + dt.timedelta(days=1)).date(),
        dt.time.min,
    )
    tomorrow_end = tomorrow_start + dt.timedelta(days=1)

    tenant_ids = _active_tenant_ids()
    total_enqueued = 0
    total_meetings = 0

    for tid in tenant_ids:
        tenant = db.session.get(Tenant, tid)
        if tenant is None:
            continue
        set_tenant(tenant)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tid)}"))
        try:
            meetings = (
                db.session.query(GroupMeeting)
                .filter(
                    GroupMeeting.scheduled_at >= tomorrow_start,
                    GroupMeeting.scheduled_at < tomorrow_end,
                    GroupMeeting.status == "scheduled",
                )
                .order_by(GroupMeeting.scheduled_at.asc())
                .limit(limit_per_tenant)
                .all()
            )
            total_meetings += len(meetings)

            for meeting in meetings:
                attendee_rows = (
                    db.session.query(GroupAttendance.member_id)
                    .join(GroupMeeting, GroupMeeting.id == GroupAttendance.meeting_id)
                    .filter(
                        GroupMeeting.cycle_id == meeting.cycle_id,
                        GroupMeeting.meeting_number < meeting.meeting_number,
                    )
                    .distinct()
                    .all()
                )
                member_ids = [r[0] for r in attendee_rows]
                if not member_ids:
                    member_ids = [m.id for m in Member.query.filter_by(tenant_id=tid).all()]

                already = {
                    row.dedupe_key
                    for row in SmsOutbox.query.filter_by(tenant_id=tid)
                    .filter(SmsOutbox.dedupe_key.like(f"meeting_reminder:{meeting.id}:%"))
                    .all()
                }

                meeting_date = meeting.scheduled_at.strftime("%a %d %b")
                meeting_time = meeting.scheduled_at.strftime("%H:%M")

                for mid in member_ids:
                    dedupe_key = f"meeting_reminder:{meeting.id}:{mid}"
                    if dedupe_key in already:
                        continue
                    member = db.session.get(Member, mid)
                    if member is None:
                        continue
                    try:
                        SmsService.enqueue(
                            member=member,
                            event_code="meeting_reminder",
                            context={
                                "group_name": tenant.name,
                                "meeting_date": meeting_date,
                                "meeting_time": meeting_time,
                            },
                            dedupe_key=dedupe_key,
                        )
                        total_enqueued += 1
                    except Exception:
                        current_app.logger.exception(
                            "dispatch_meeting_reminders: enqueue failed "
                            "for meeting=%s member=%s",
                            meeting.id,
                            mid,
                        )

            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception(
                "dispatch_meeting_reminders: tenant %s scan failed",
                tid,
            )
            raise
        finally:
            clear_tenant()

    current_app.logger.info(
        "dispatch_meeting_reminders: enqueued=%s meetings=%s tenants=%s",
        total_enqueued,
        total_meetings,
        len(tenant_ids),
    )
    return {
        "enqueued": total_enqueued,
        "meetings_scanned": total_meetings,
        "tenants_scanned": len(tenant_ids),
    }


def register(celery):
    """Register this module's tasks with the given Celery instance."""
    celery.task(name="app.tasks.notification_tasks.deliver_sms")(deliver_sms)
    celery.task(name="app.tasks.notification_tasks.dispatch_due_sms")(dispatch_due_sms)
    celery.task(
        name="app.tasks.notification_tasks.dispatch_meeting_reminders",
    )(dispatch_meeting_reminders)
