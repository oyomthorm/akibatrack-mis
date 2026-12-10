"""Data retention purge jobs (ADR-0054).

Three ceiling-based purges per §6.5:
  - user_sessions:      expires_at < as_of - 30d
  - sms_delivery_log:   created_at < as_of - 730d  (then sms_outbox)
  - member_pii_escrow:  retain_until < as_of - 30d

Floor classes (member accounts 10y, GL 7y, audit log 5y) are NOT
touched — those are obligations to preserve, not delete.

Per-tenant isolation follows the same pattern as
`auto_erase_exited_members` (ADR-0051 D11) and `batch_scan_all_tenants`
(ADR-0052 D3): platform-admin enumeration, then strict tenant_context
for the delete itself so RLS enforces the boundary during the DELETE.

Bulk deletes go through `Query.delete(synchronize_session=False)`,
which issues a single DELETE per table and does NOT fire per-object
ORM events. That means no `AuditLog` rows are generated for the
purge — matching D7 ("application-log evidence only"). It also
respects the ORM tenant filter (`_filter_by_tenant` injects
`WHERE tenant_id = current`) and the DB-level RLS policy (FORCE
applies to the table owner too). Both layers must agree, which they
do because we set tenant_context before the delete.

The SMS pair order matters: `sms_delivery_log.outbox_id` cascades on
`ON DELETE CASCADE`. Logs go first (their own `created_at` age), then
outbox (cascades any late-written retry logs whose parent outbox was
just deleted).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from flask import current_app

from ....core.egress.schema import EgressEvent
from ....core.tenancy.context import (
    clear_all,
    set_platform_admin,
    tenant_context,
)
from ....extensions import db
from ....platform.tenants.models import Tenant
from ...identity.models import UserSession
from ...members.models import MemberPiiEscrow
from ...notifications.models import SmsDeliveryLog, SmsOutbox

#: Session rows whose expires_at is older than this many days before
#: `as_of` are purged. Matches §6.5 "30 days max".
_SESSION_GRACE_DAYS = 30

#: SMS rows whose created_at is older than this many days before
#: `as_of` are purged. 730 not 365*2 = calendar-drift safety (never
#: purges early).
_SMS_RETENTION_DAYS = 730

#: Escrow rows whose retain_until (a DATE) is older than this many
#: days before `as_of` are purged. 30d grace per ADR-0054 D4.
_ESCROW_GRACE_DAYS = 30

#: Egress events whose created_at is older than this many days before
#: `as_of` are purged. 90d ceiling per ADR-0055 D10; operational
#: telemetry, not a §6.5 preservation-floor class.
_EGRESS_RETENTION_DAYS = 90


def _cutoff_datetime(as_of: date, days_ago: int) -> datetime:
    """as_of minus days_ago, at midnight UTC, as aware datetime."""
    return datetime.combine(
        as_of - timedelta(days=days_ago),
        time.min,
        tzinfo=UTC,
    )


def _cutoff_date(as_of: date, days_ago: int) -> date:
    """as_of minus days_ago, as plain date (for retain_until which is DATE)."""
    return as_of - timedelta(days=days_ago)


class RetentionService:
    """Purge jobs for the three ceiling classes in §6.5 (ADR-0054)."""

    @classmethod
    def purge_sessions(cls, tenant_id: int, as_of: date) -> int:
        """Delete user_sessions rows whose expires_at < as_of - 30d.

        Returns the number of rows deleted.
        """
        cutoff = _cutoff_datetime(as_of, _SESSION_GRACE_DAYS)
        n = (
            db.session.query(UserSession)
            .filter(UserSession.tenant_id == tenant_id)
            .filter(UserSession.expires_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return int(n or 0)

    @classmethod
    def purge_sms(cls, tenant_id: int, as_of: date) -> tuple[int, int]:
        """Delete SMS log rows (then outbox rows) older than 730d.

        Returns (logs_deleted, outbox_deleted).

        Logs first: their own created_at is the age predicate. Outbox
        second: cascade cleans up any retry logs written after the
        outbox's cutoff window.
        """
        cutoff = _cutoff_datetime(as_of, _SMS_RETENTION_DAYS)
        logs = (
            db.session.query(SmsDeliveryLog)
            .filter(SmsDeliveryLog.tenant_id == tenant_id)
            .filter(SmsDeliveryLog.created_at < cutoff)
            .delete(synchronize_session=False)
        )
        outbox = (
            db.session.query(SmsOutbox)
            .filter(SmsOutbox.tenant_id == tenant_id)
            .filter(SmsOutbox.created_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return int(logs or 0), int(outbox or 0)

    @classmethod
    def purge_escrow(cls, tenant_id: int, as_of: date) -> int:
        """Delete member_pii_escrow rows whose retain_until < as_of - 30d.

        Returns the number of rows deleted. The corresponding
        member_dsr_requests row survives — its escrow_id FK is
        ON DELETE SET NULL, so the compliance record remains intact
        without the sealed PII blob.
        """
        cutoff = _cutoff_date(as_of, _ESCROW_GRACE_DAYS)
        n = (
            db.session.query(MemberPiiEscrow)
            .filter(MemberPiiEscrow.tenant_id == tenant_id)
            .filter(MemberPiiEscrow.retain_until < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return int(n or 0)

    @classmethod
    def purge_egress(cls, tenant_id: int, as_of: date) -> int:
        """Delete egress_events rows whose created_at < as_of - 90d.

        Returns the number of rows deleted.

        Egress is operational telemetry, not a §6.5 floor class — 90d
        is a policy ceiling per ADR-0055 D10, purgeable without a
        preservation obligation. Volume bounded today by SMS+KYC
        (thousands/day/tenant); revisit (partitioning) at
        ~1M/day/tenant per ADR-0055 Revisit criteria.
        """
        cutoff = _cutoff_datetime(as_of, _EGRESS_RETENTION_DAYS)
        n = (
            db.session.query(EgressEvent)
            .filter(EgressEvent.tenant_id == tenant_id)
            .filter(EgressEvent.created_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return int(n or 0)

    @classmethod
    def run_all(cls, as_of: date | None = None) -> dict:
        """Enumerate active tenants, purge each in its own context.

        Returns a dict with per-class totals plus tenant count and
        error list. A single tenant's failure is logged and does not
        abort the batch — same discipline as the DSR and anomaly batch
        tasks.
        """
        as_of = as_of or date.today()

        clear_all()
        set_platform_admin(True)
        try:
            tenant_ids = [
                t.id
                for t in (
                    db.session.query(Tenant)
                    .filter(Tenant.status.in_(("active", "trial", "suspended")))
                    .all()
                )
            ]
        finally:
            clear_all()

        totals = {
            "sessions": 0,
            "sms_logs": 0,
            "sms_outbox": 0,
            "escrow": 0,
            "egress": 0,
        }
        errors: list[tuple[int, str]] = []

        for tid in tenant_ids:
            tenant = db.session.get(Tenant, tid)
            if tenant is None:
                continue
            try:
                with tenant_context(tenant):
                    n_sess = cls.purge_sessions(tid, as_of)
                    totals["sessions"] += n_sess
                    current_app.logger.info(
                        "retention_purge: table=user_sessions tenant=%d " "purged=%d as_of=%s",
                        tid,
                        n_sess,
                        as_of.isoformat(),
                    )

                    n_logs, n_outbox = cls.purge_sms(tid, as_of)
                    totals["sms_logs"] += n_logs
                    totals["sms_outbox"] += n_outbox
                    current_app.logger.info(
                        "retention_purge: table=sms tenant=%d " "logs=%d outbox=%d as_of=%s",
                        tid,
                        n_logs,
                        n_outbox,
                        as_of.isoformat(),
                    )

                    n_esc = cls.purge_escrow(tid, as_of)
                    totals["escrow"] += n_esc
                    current_app.logger.info(
                        "retention_purge: table=member_pii_escrow " "tenant=%d purged=%d as_of=%s",
                        tid,
                        n_esc,
                        as_of.isoformat(),
                    )

                    n_egr = cls.purge_egress(tid, as_of)
                    totals["egress"] += n_egr
                    current_app.logger.info(
                        "retention_purge: table=egress_events " "tenant=%d purged=%d as_of=%s",
                        tid,
                        n_egr,
                        as_of.isoformat(),
                    )
            except Exception as exc:
                db.session.rollback()
                errors.append((tid, str(exc)))
                current_app.logger.exception(
                    "retention_purge: error for tenant=%d",
                    tid,
                )

        if errors:
            current_app.logger.error(
                "retention_purge: %d tenant(s) failed: %s",
                len(errors),
                errors[:10],
            )
        else:
            current_app.logger.info(
                "retention_purge: complete as_of=%s tenants=%d "
                "sessions=%d sms_logs=%d sms_outbox=%d escrow=%d egress=%d",
                as_of.isoformat(),
                len(tenant_ids),
                totals["sessions"],
                totals["sms_logs"],
                totals["sms_outbox"],
                totals["escrow"],
                totals["egress"],
            )

        return {**totals, "tenants": len(tenant_ids), "errors": errors}
