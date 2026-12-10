"""SMS delivery pipeline (ADR-0049, Phase 7.2).

Two entry points:
  enqueue()  - writes a sms_outbox row inside the caller's transaction
  send()     - loads an outbox row, delivers it, updates the log/usage

Both check the "sms_notifications" feature flag (kill switch). enqueue()
writes even when the flag is off (status='feature_disabled') so the audit
trail records intent. send() re-checks the flag so a mid-flight flip
stops delivery.

Opt-in is checked in send(), not enqueue() - a member may flip opt-out
between the two, and we want the newest preference to win. Critical
events (loan approval, fine applied, shareout computed) bypass opt-out:
they are transactional disclosures the member has a right to receive.

The adapter is injected rather than constructed in send() so tests can
substitute a fake without patching requests.post globally.
"""

from __future__ import annotations

import datetime as dt
import pathlib
from typing import Any

import jinja2
from flask import current_app
from sqlalchemy import select

from ....core.models.base import TenantMixin  # noqa: F401  (documentation)
from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ...features.services.feature_service import FeatureService
from ..models import (
    NotificationPreference,
    SmsDeliveryLog,
    SmsOutbox,
    SmsUsage,
)

# Events whose delivery cannot be opted out of (transactional
# disclosures per ADR-0049 Decision 1).
CRITICAL_EVENTS = frozenset(
    {
        "loan_approved",
        "fine_applied",
        "shareout_computed",
    }
)

MAX_ATTEMPTS = 3
# Backoff schedule (seconds) applied after attempt N fails. Index N-1.
# Length matches MAX_ATTEMPTS-1 because the last attempt dead-letters
# rather than reschedules.
RETRY_BACKOFF_SEC = (60, 300, 900)

_TEMPLATE_DIR = pathlib.Path(__file__).resolve().parent.parent / "templates" / "sms"
_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=False,
    keep_trailing_newline=False,
)


class SmsError(Exception):
    """Raised for programming errors (bad event code, missing config)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class SmsService:
    """Enqueue and deliver SMS.

    enqueue() does NOT commit - the caller owns the transaction (event
    sources write the outbox row atomically with the domain event).
    send() DOES commit - it is a self-contained transaction, one
    delivery attempt.
    """

    # -- enqueue ----------------------------------------------------

    @staticmethod
    def enqueue(
        member,
        event_code: str,
        context: dict[str, Any],
        dedupe_key: str | None = None,
        scheduled_for: dt.datetime | None = None,
        *,
        adapter=None,
        critical: bool = False,
    ) -> SmsOutbox | None:
        """Queue an SMS for delivery.

        Returns the created (or pre-existing, if dedupe hit) row, or
        None if the template does not exist for this event code.
        """
        if not _template_exists(event_code):
            raise SmsError(
                "unknown_event",
                f"No SMS template for event code {event_code!r}",
            )

        tenant_id = member.tenant_id or get_tenant_id()
        if tenant_id is None:
            raise SmsError(
                "no_tenant",
                "Cannot enqueue SMS without a tenant context",
            )

        # Dedupe: if a row already exists for this key, return it.
        if dedupe_key:
            existing = SmsOutbox.query.filter_by(
                tenant_id=tenant_id,
                dedupe_key=dedupe_key,
            ).first()
            if existing is not None:
                return existing

        now = scheduled_for or dt.datetime.utcnow()
        period = _period_of(now)

        # Feature flag first - if disabled, record intent but do not
        # dispatch. Distinct status so admin UIs can filter.
        if not FeatureService.is_enabled("sms_notifications"):
            row = _build_outbox(
                tenant_id=tenant_id,
                member=member,
                event_code=event_code,
                context=context,
                dedupe_key=dedupe_key,
                scheduled_for=now,
                status="feature_disabled",
                last_error="feature_disabled",
                critical=critical,
            )
            db.session.add(row)
            db.session.flush()
            return row

        # Quota check.
        if _quota_remaining(tenant_id, period) <= 0:
            row = _build_outbox(
                tenant_id=tenant_id,
                member=member,
                event_code=event_code,
                context=context,
                dedupe_key=dedupe_key,
                scheduled_for=now,
                status="quota_exceeded",
                last_error="quota_exceeded",
                critical=critical,
            )
            db.session.add(row)
            db.session.flush()
            return row

        row = _build_outbox(
            tenant_id=tenant_id,
            member=member,
            event_code=event_code,
            context=context,
            dedupe_key=dedupe_key,
            scheduled_for=now,
            status="pending",
            critical=critical,
        )
        db.session.add(row)
        db.session.flush()
        return row

    # -- send -------------------------------------------------------

    @staticmethod
    def send(outbox_id: int, adapter=None) -> dict:
        """Deliver one outbox row. Owns its transaction.

        Returns a dict with at least {"status": <final outbox status>}.
        Idempotent: a row already in a terminal state (sent, failed,
        dead_letter, skipped_opt_out, quota_exceeded, feature_disabled)
        returns without side effects.
        """
        # with_for_update guards against double-send if two workers
        # dispatch the same row concurrently. The second worker blocks
        # until the first commits, then sees status != pending and
        # early-returns (idempotency below).
        row = db.session.execute(
            select(SmsOutbox).where(SmsOutbox.id == outbox_id).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            raise SmsError("not_found", f"sms_outbox id={outbox_id}")
        if row.status not in ("pending", "sending"):
            return {"status": row.status, "outbox_id": outbox_id}

        # Mid-flight kill switch. Flip to skipped so retries stop.
        if not FeatureService.is_enabled("sms_notifications"):
            _finalize_skip(
                row,
                "feature_disabled",
                "SMS feature flag turned off mid-flight",
            )
            db.session.commit()
            return {"status": row.status, "outbox_id": outbox_id}

        # Opt-in check (critical rows exempt; ADR-0050 section 2.4).
        if not row.critical and not _is_opted_in(row.recipient_member_id, row.template_code):
            _finalize_skip(
                row,
                "skipped_opt_out",
                "Member opted out of this event",
            )
            db.session.commit()
            return {"status": row.status, "outbox_id": outbox_id}

        if adapter is None:
            from .africastalking_adapter import AfricaTalkingAdapter

            adapter = AfricaTalkingAdapter()

        # Decrypt phone. Member.phone_enc uses a per-tenant derived key
        # (see MemberService._tenant_key), NOT the app.enc_key that
        # decrypt_sql uses. Call the same helper MemberService uses so
        # the keys match. BeneficiaryService follows the same pattern.
        from ...members.services.member_service import _decrypt_value

        try:
            phone = _decrypt_value(row.phone_enc_snapshot, row.tenant_id)
        except Exception as exc:
            _finalize_skip(
                row,
                "failed",
                f"decrypt_error:{type(exc).__name__}",
            )
            db.session.commit()
            return {"status": row.status, "outbox_id": outbox_id}
        if not phone:
            _finalize_skip(row, "failed", "empty_phone")
            db.session.commit()
            return {"status": row.status, "outbox_id": outbox_id}

        # Render message.
        try:
            template = _env.get_template(f"{row.template_code}.txt")
            message = template.render(**row.context_json)
        except jinja2.TemplateError as exc:
            _finalize_skip(row, "failed", f"render_error:{exc.__class__.__name__}")
            db.session.commit()
            return {"status": row.status, "outbox_id": outbox_id}

        # Mark sending to make concurrent workers skip this row.
        row.status = "sending"
        row.attempt_count = (row.attempt_count or 0) + 1
        row.last_attempt_at = dt.datetime.utcnow()
        db.session.flush()

        # Call gateway.
        result = adapter.send(to_phone=phone, message=message)

        _write_delivery_log(
            outbox=row,
            gateway=getattr(adapter, "gateway_name", "africastalking"),
            message=message,
            result=result,
        )

        if result.ok:
            row.status = "sent"
            row.last_error = None
            _bump_usage(row.tenant_id, _period_of(row.scheduled_for), success=True)
        else:
            row.last_error = result.error_message or "send_failed"
            if row.attempt_count >= MAX_ATTEMPTS:
                row.status = "dead_letter"
                _bump_usage(
                    row.tenant_id,
                    _period_of(row.scheduled_for),
                    success=False,
                )
            else:
                backoff = RETRY_BACKOFF_SEC[row.attempt_count - 1]
                row.status = "pending"
                row.scheduled_for = dt.datetime.utcnow() + dt.timedelta(
                    seconds=backoff,
                )

        db.session.commit()
        return {
            "status": row.status,
            "outbox_id": outbox_id,
            "attempt_count": row.attempt_count,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _template_exists(event_code: str) -> bool:
    return (event_code + ".txt") in _env.list_templates()


def _period_of(when: dt.datetime) -> dt.date:
    """Return the first-of-month for the given UTC datetime."""
    d = when.date() if isinstance(when, dt.datetime) else when
    return dt.date(d.year, d.month, 1)


def _build_outbox(
    *,
    tenant_id: int,
    member,
    event_code: str,
    context: dict,
    dedupe_key: str | None,
    scheduled_for: dt.datetime,
    status: str,
    last_error: str | None = None,
    critical: bool = False,
) -> SmsOutbox:
    return SmsOutbox(
        tenant_id=tenant_id,
        recipient_member_id=member.id,
        phone_enc_snapshot=member.phone_enc,
        template_code=event_code,
        context_json=context,
        status=status,
        scheduled_for=scheduled_for,
        dedupe_key=dedupe_key,
        last_error=last_error,
        critical=critical,
    )


def _is_opted_in(member_id: int | None, event_code: str) -> bool:
    if event_code in CRITICAL_EVENTS:
        return True
    if member_id is None:
        # No member linked (future non-member recipients) - default to
        # opt-in. Member-linked events get preference lookup below.
        return True
    pref = NotificationPreference.query.filter_by(
        member_id=member_id,
        channel="sms",
        event_code=event_code,
    ).first()
    return pref is None or pref.opted_in


def _quota_remaining(tenant_id: int, period: dt.date) -> int:
    from ....platform.tenants.models import Tenant

    tenant = db.session.get(Tenant, int(tenant_id))
    plan = (tenant.plan if tenant else "free") or "free"
    cap = current_app.config.get("SMS_QUOTA_BY_PLAN", {}).get(plan, 50)

    usage = SmsUsage.query.filter_by(
        tenant_id=tenant_id,
        period=period,
    ).first()
    used = (usage.sent_count + usage.failed_count) if usage else 0

    # In-flight = pending + sending rows scheduled within this period.
    month_start = dt.datetime.combine(period, dt.time.min)
    next_month = (
        dt.date(period.year + 1, 1, 1)
        if period.month == 12
        else dt.date(period.year, period.month + 1, 1)
    )
    month_end = dt.datetime.combine(next_month, dt.time.min)
    in_flight = SmsOutbox.query.filter(
        SmsOutbox.status.in_(("pending", "sending")),
        SmsOutbox.scheduled_for >= month_start,
        SmsOutbox.scheduled_for < month_end,
    ).count()

    return cap - used - in_flight


def _bump_usage(tenant_id: int, period: dt.date, *, success: bool) -> None:
    row = SmsUsage.query.filter_by(
        tenant_id=tenant_id,
        period=period,
    ).first()
    if row is None:
        row = SmsUsage(
            tenant_id=tenant_id,
            period=period,
            sent_count=0,
            failed_count=0,
            cost_ugx=0,
        )
        db.session.add(row)
        db.session.flush()

    if success:
        row.sent_count = (row.sent_count or 0) + 1
        unit = current_app.config.get("SMS_UNIT_COST_UGX", 30)
        row.cost_ugx = (row.cost_ugx or 0) + unit
    else:
        row.failed_count = (row.failed_count or 0) + 1
    row.last_updated = dt.datetime.utcnow()


def _finalize_skip(row: SmsOutbox, status: str, reason: str) -> None:
    row.status = status
    row.last_error = reason
    row.last_attempt_at = dt.datetime.utcnow()


def _write_delivery_log(
    *,
    outbox: SmsOutbox,
    gateway: str,
    message: str,
    result,
) -> None:
    """Persist an attempt to sms_delivery_log with redacted bodies."""
    request_body = {
        "template": outbox.template_code,
        "message_length": len(message or ""),
        "to_phone": "<redacted>",
    }
    response_body = None
    if result.raw_response is not None:
        # AT's response can include a full phone; drop it before logging.
        redacted = dict(result.raw_response)
        if "SMSMessageData" in redacted:
            recips = (redacted.get("SMSMessageData") or {}).get("Recipients")
            if isinstance(recips, list):
                for r in recips:
                    if isinstance(r, dict) and "number" in r:
                        r["number"] = "<redacted>"
        response_body = redacted

    log = SmsDeliveryLog(
        tenant_id=outbox.tenant_id,
        outbox_id=outbox.id,
        attempt_number=int(outbox.attempt_count or 1),
        gateway=gateway,
        gateway_message_id=result.message_id,
        request_body=request_body,
        response_body=response_body,
        http_status=result.http_status,
        status="ok" if result.ok else "error",
        error_message=result.error_message,
    )
    db.session.add(log)
    db.session.flush()
