"""Timezone regression tests -- debts [78]/[79]/[80]/[81] (Phase 10.7).

The bugs covered here only manifest at KLA 00:00-03:00 (22:00-00:00 UTC
previous day). Without a frozen clock, a 13:00 test run cannot prove
the fix works -- the test also passed before the fix at that hour.

freezegun freezes datetime.now/utcnow/date.today. The frozen value
becomes the data that production code writes to the DB, so DB-level
constraints and query windows behave exactly as they would at midnight.

Frozen timestamp: 2026-11-06 22:30:00 UTC = 2026-11-07 01:30 KLA.
This is the exact midnight-rollover moment where UTC date (Nov 6) differs
from KLA date (Nov 7).

Two implementation lessons from first attempts on this file:

1. Context manager form (with freeze_time(...)), not decorator form.
   Decorator form patches datetime at setup and can leak if the test
   raises. Context manager restores via try/finally inside the test.

2. Escrow retain_until uses +INTERVAL '10 years' (calendar years, 3653
   days for a 2026-11-06 seal), not +3650 days. Using 3650 gives a date
   3 days short of what the constraint expects, causing CheckViolation
   for the wrong reason (arithmetic, not TZ). Use the production
   _RETENTION_DAYS constant to stay in lockstep with the service.

3. Meeting reminder test leaves one active group_cycle behind (created
   by _setup_cycle). Explicitly close it in a finally block so
   subsequent tests (unit/test_cycle_service.py) don't hit
   ux_group_cycles_one_active_per_tenant.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from flask import g
from freezegun import freeze_time
from sqlalchemy import text as _text

from app.conftest import use_tenant
from app.extensions import db

KLA = ZoneInfo("Africa/Kampala")
# 2026-11-06 22:30 UTC = 2026-11-07 01:30 KLA -- midnight rollover.
_FROZEN_UTC = "2026-11-06 22:30:00"


# ---------------------------------------------------------------------------
# Fixture -- local copy of the sibling-module fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def sms_enabled(app, tenant):
    """Enable sms_notifications flag for the tenant.

    Duplicated from tests/integration/test_meeting_reminder_task.py;
    pytest does not share fixtures across modules without a conftest
    or plugin registration.
    """
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                TenantFeatureFlag(
                    flag="sms_notifications",
                    enabled=True,
                )
            )
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)
    yield


def _close_active_cycles(app, tenant):
    """Close any active group_cycles left behind. Called in try/finally
    from tests that create them via _setup_cycle so subsequent tests
    don't hit the one-active-per-tenant unique constraint."""
    from app.tenants.group.models import GroupCycle  # (import check)

    with app.app_context(), use_tenant(tenant):
        db.session.execute(
            _text(
                "UPDATE group_cycles SET status='closed' "
                "WHERE tenant_id = :tid AND status = 'active'"
            ),
            {"tid": tenant["id"]},
        )
        db.session.commit()


# ---------------------------------------------------------------------------
# [78]/[79] -- escrow retention floor
# ---------------------------------------------------------------------------


def test_escrow_retention_floor_passes_at_kla_midnight(app, tenant):
    """[78]/[79]: constraint must accept sealed_at at KLA 01:30.

    Before migration 0068: (sealed_at + 10y)::date evaluated in session
    TZ (KLA) = 2036-11-07 while retain_until = sealed_at.date()+10y (UTC
    calendar) = 2036-11-06 -> CheckViolation.

    After: ((sealed_at + 10y) AT TIME ZONE 'UTC')::date = 2036-11-06 ->
    constraint satisfied.

    Uses _RETENTION_DAYS from dsr_service.py to stay in lockstep with
    production. First attempt hardcoded +3650 days, which is 3 short of
    the +10 calendar years the constraint expects (leap days), causing
    a CheckViolation for arithmetic reasons unrelated to timezone.
    """
    from app.tenants.members.models import MemberPiiEscrow
    from app.tenants.members.services.dsr_service import _RETENTION_DAYS

    with freeze_time(_FROZEN_UTC):
        now_utc = datetime.now(UTC)
        assert now_utc.date() != now_utc.astimezone(KLA).date(), (
            f"frozen clock sanity check failed: expected UTC date != KLA date "
            f"at KLA 01:30, got UTC={now_utc.date()} KLA={now_utc.astimezone(KLA).date()}"
        )

        with app.app_context(), use_tenant(tenant):
            escrow = MemberPiiEscrow(
                tenant_id=tenant["id"],
                original_member_id=999_999,
                sealed_at=now_utc,
                retain_until=now_utc.date() + timedelta(days=_RETENTION_DAYS),
                pii_blob=b"\x00",
            )
            db.session.add(escrow)
            db.session.commit()
            assert escrow.id is not None


# ---------------------------------------------------------------------------
# [80] -- meeting reminder "tomorrow"
# ---------------------------------------------------------------------------


def test_meeting_reminder_finds_kla_tomorrow(app, tenant, sms_enabled):
    """[80]: at KLA 01:30, a meeting scheduled KLA-tomorrow must be
    found by dispatch_meeting_reminders.

    Before fix: production computed tomorrow from utcnow().date(),
    i.e. UTC-tomorrow = KLA-today, while test seeded KLA-tomorrow.
    Query window missed the meeting entirely.
    """
    from app.tasks.notification_tasks import dispatch_meeting_reminders
    from app.tenants.notifications.models import SmsOutbox
    from tests.integration.test_meeting_reminder_task import _setup_cycle

    try:
        with freeze_time(_FROZEN_UTC):
            tomorrow_kla = (datetime.now(KLA) + timedelta(days=1)).date()
            _setup_cycle(app, tenant, start_date=tomorrow_kla)

            with app.app_context():
                dispatch_meeting_reminders()

            with app.app_context(), use_tenant(tenant):
                count = SmsOutbox.query.filter_by(
                    template_code="meeting_reminder",
                ).count()
                assert count > 0, (
                    "meeting reminder not enqueued at KLA 01:30 -- "
                    "production is using UTC-tomorrow instead of KLA-tomorrow"
                )
    finally:
        _close_active_cycles(app, tenant)


# ---------------------------------------------------------------------------
# [81] -- collateral disposal deadline
# ---------------------------------------------------------------------------


def test_collateral_deadline_is_365_days_at_kla_midnight(
    app,
    tenant,
    make_disbursed_loan,
):
    """[81]: disposal_deadline must be exactly 365 days after foreclosed_at,
    measured in KLA calendar dates.
    """
    from app.tenants.loans.models import Loan
    from app.tenants.loans.services import collateral_service as cs

    loan_id = make_disbursed_loan()

    with freeze_time(_FROZEN_UTC):
        with app.app_context(), use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
            )
            cs.mark_foreclosed(c, actor_id=99, reason="Default")
            db.session.refresh(c)

            assert c.foreclosed_at is not None
            assert c.disposal_deadline is not None

            delta = (c.disposal_deadline - c.foreclosed_at.astimezone(KLA).date()).days
            assert delta == 365, (
                f"expected 365-day disposal window (KLA date math), got {delta}. "
                f"foreclosed_at KLA={c.foreclosed_at.astimezone(KLA).isoformat()} "
                f"disposal_deadline={c.disposal_deadline}"
            )
