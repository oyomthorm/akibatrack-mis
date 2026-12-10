"""Integration tests for loan_approved + shareout_computed wiring (Phase 7.4b).

Mirrors test_fine_sms_enqueue.py's pattern: autouse fixture closes any
leaked active cycles, and _setup closes prior active cycles at start so
tests in this file run cleanly alongside other group tests.
"""

import datetime as dt
import logging
import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest
from flask import g
from sqlalchemy import text as _text

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.services.loan_service import GroupLoanService
from app.tenants.group.services.shareout_service import ShareoutService
from app.tenants.notifications.models import SmsOutbox
from app.tenants.notifications.services.sms_service import SmsService


@pytest.fixture
def sms_enabled(app, tenant):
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
    with app.app_context():
        with use_tenant(tenant):
            TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).delete()
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)


@pytest.fixture(autouse=True)
def _close_active_cycles_after_test(app, tenant):
    yield
    try:
        with app.app_context():
            with use_tenant(tenant):
                db.session.execute(
                    _text(
                        "UPDATE group_cycles SET status = 'closed' "
                        "WHERE tenant_id = :tid AND status = 'active'"
                    ),
                    {"tid": tenant["id"]},
                )
                db.session.commit()
    except Exception:
        pass


def _setup(app, tenant, n_members=3):
    """Cycle + positions + start + first meeting. Returns IDs."""
    from app.tenants.group.models import GroupMeeting, GroupPosition
    from app.tenants.group.services.cycle_service import CycleService
    from app.tenants.group.services.meeting_service import MeetingService
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            db.session.execute(
                _text(
                    "UPDATE group_cycles SET status = 'closed' "
                    "WHERE tenant_id = :tid AND status = 'active'"
                ),
                {"tid": tid},
            )
            db.session.flush()

            branch = Branch.query.filter_by(tenant_id=tid).first()
            members = []
            for i in range(n_members):
                m = MemberService.create(
                    tenant_id=tid,
                    actor_id=None,
                    data={
                        "first_name": f"L{i}_{tag}",
                        "last_name": "Test",
                        "phone": f"07{tag[:6]}{i:02d}",
                        "date_of_birth": dt.date(1990, 1, 1),
                        "gender": "male",
                        "branch_id": branch.id,
                    },
                )
                members.append(m)

            cycle = CycleService.create(
                label=f"LoanTest {tag}",
                start_date=dt.date(2026, 6, 1),
                end_date=dt.date(2026, 6, 22),
                share_price=Decimal("5000.00"),
                opening_cash=Decimal("0.00"),
                default_interest_rate=Decimal("0.10"),
            )
            for kind, m in (
                ("chair", members[0]),
                ("secretary", members[1]),
                ("treasurer", members[2]),
            ):
                db.session.add(
                    GroupPosition(
                        tenant_id=tid,
                        cycle_id=cycle.id,
                        position=kind,
                        member_id=m.id,
                        since_date=cycle.start_date,
                    )
                )
            db.session.flush()

            CycleService.start(cycle, user=None)
            db.session.flush()
            meeting = (
                GroupMeeting.query.filter_by(cycle_id=cycle.id)
                .order_by(GroupMeeting.meeting_number)
                .first()
            )
            MeetingService.start(meeting, user=None)
            db.session.commit()
            return {
                "cycle_id": cycle.id,
                "meeting_id": meeting.id,
                "member_ids": [m.id for m in members],
            }


def _add_savings(app, tenant, cycle_id, member_ids, amount="1000.00"):
    """Add one savings entry per member to the cycle's first meeting."""
    from app.tenants.group.models import GroupMeeting, GroupMeetingEntry

    with app.app_context():
        with use_tenant(tenant):
            meeting = (
                GroupMeeting.query.filter_by(cycle_id=cycle_id)
                .order_by(GroupMeeting.meeting_number)
                .first()
            )
            for mid in member_ids:
                db.session.add(
                    GroupMeetingEntry(
                        tenant_id=tenant["id"],
                        meeting_id=meeting.id,
                        member_id=mid,
                        savings_amount=Decimal(amount),
                    )
                )
            db.session.commit()


def _close_meeting(app, tenant, meeting_id):
    """Close a meeting with zero variance (physical == expected).

    ShareoutService.create_run requires at least one closed meeting
    (_compute_cash_at_shareout reads the last closed meeting's
    cash_closing). Tests must close the meeting before calling
    create_run.
    """
    from app.tenants.group.models import GroupMeeting
    from app.tenants.group.services.cashbox_service import CashboxService
    from app.tenants.group.services.meeting_service import MeetingService

    with app.app_context():
        with use_tenant(tenant):
            meeting = db.session.get(GroupMeeting, meeting_id)
            expected = CashboxService.compute_expected(meeting)
            MeetingService.close(meeting, physical=expected, user=None)
            db.session.commit()


# ---------------------------------------------------------------------------
# loan_approved
# ---------------------------------------------------------------------------


def test_loan_approve_enqueues_one_outbox(app, tenant, sms_enabled):
    setup = _setup(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupMeeting
            from app.tenants.members.models import Member

            cycle_id = setup["cycle_id"]
            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_ids"][0])

            from app.tenants.group.models import GroupCycle

            cycle = db.session.get(GroupCycle, cycle_id)
            loan = GroupLoanService.create(
                cycle=cycle,
                member=member,
                principal=Decimal("3000.00"),
                term_meetings=2,
                interest_rate=Decimal("0.10"),
                user=None,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(
                loan,
                meeting=meeting,
                user=None,
            )
            db.session.commit()

            rows = SmsOutbox.query.filter_by(
                template_code="loan_approved",
            ).all()
            assert len(rows) == 1
            assert rows[0].recipient_member_id == member.id
            assert rows[0].status == "pending"
            assert rows[0].dedupe_key == f"loan_approved:{loan.id}"
            ctx = rows[0].context_json
            assert ctx["amount"] == "3000.00"
            assert "2 meeting" in ctx["due_date"]


def test_loan_approve_does_not_double_enqueue(app, tenant, sms_enabled):
    """Re-calling approve_and_disburse raises before enqueue (status guard)."""
    setup = _setup(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.classification import GroupError
            from app.tenants.group.models import GroupCycle, GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_ids"][0])
            cycle = db.session.get(GroupCycle, setup["cycle_id"])

            loan = GroupLoanService.create(
                cycle=cycle,
                member=member,
                principal=Decimal("3000.00"),
                term_meetings=2,
                interest_rate=Decimal("0.10"),
                user=None,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(loan, meeting=meeting, user=None)
            db.session.commit()

            with pytest.raises(GroupError):
                GroupLoanService.approve_and_disburse(
                    loan,
                    meeting=meeting,
                    user=None,
                )

            assert (
                SmsOutbox.query.filter_by(
                    template_code="loan_approved",
                ).count()
                == 1
            )


# ---------------------------------------------------------------------------
# shareout_computed
# ---------------------------------------------------------------------------


def test_shareout_create_run_enqueues_per_payout(app, tenant, sms_enabled):
    setup = _setup(app, tenant)
    _add_savings(app, tenant, setup["cycle_id"], setup["member_ids"])
    _close_meeting(app, tenant, setup["meeting_id"])

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.classification import CycleStatus
            from app.tenants.group.models import GroupCycle

            cycle = db.session.get(GroupCycle, setup["cycle_id"])
            cycle.status = CycleStatus.CLOSING.value
            db.session.commit()

            _ = ShareoutService.create_run(cycle, user=None)
            db.session.commit()

            rows = SmsOutbox.query.filter_by(
                template_code="shareout_computed",
            ).all()
            assert len(rows) == 3  # 3 members, one SMS each
            for r in rows:
                assert r.recipient_member_id in setup["member_ids"]
                assert r.dedupe_key.startswith("shareout_computed:")
                assert "payout" in r.context_json
                assert "group_name" in r.context_json


def test_shareout_no_savings_no_sms(app, tenant, sms_enabled):
    """No savings entries -> create_run raises 'no_savings'; no SMS."""
    setup = _setup(app, tenant)
    _close_meeting(app, tenant, setup["meeting_id"])

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.classification import CycleStatus, GroupError
            from app.tenants.group.models import GroupCycle

            cycle = db.session.get(GroupCycle, setup["cycle_id"])
            cycle.status = CycleStatus.CLOSING.value
            db.session.commit()

            with pytest.raises(GroupError) as exc:
                ShareoutService.create_run(cycle, user=None)
            assert exc.value.code == "no_savings"
            db.session.rollback()

            assert (
                SmsOutbox.query.filter_by(
                    template_code="shareout_computed",
                ).count()
                == 0
            )


class _LogCapture(logging.Handler):
    """Minimal handler that captures emitted log records for inspection."""

    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def test_approve_and_disburse_swallows_sms_enqueue_failure(app, tenant, sms_enabled):
    """[113] If SMS enqueue raises, the loan is still disbursed and the
    exception is logged (does not propagate to the caller).
    """
    setup = _setup(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupCycle, GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_ids"][0])
            cycle = db.session.get(GroupCycle, setup["cycle_id"])

            loan = GroupLoanService.create(
                cycle=cycle,
                member=member,
                principal=Decimal("3000.00"),
                term_meetings=2,
                interest_rate=Decimal("0.10"),
                user=None,
            )
            db.session.flush()

            capture = _LogCapture()
            app.logger.addHandler(capture)
            try:
                with patch.object(
                    SmsService,
                    "enqueue",
                    side_effect=RuntimeError("boom"),
                ):
                    returned = GroupLoanService.approve_and_disburse(
                        loan,
                        meeting=meeting,
                        user=None,
                    )
            finally:
                app.logger.removeHandler(capture)

            db.session.commit()

            assert returned is loan
            assert loan.status == "active"
            assert (
                SmsOutbox.query.filter_by(
                    template_code="loan_approved",
                ).count()
                == 0
            )

            exc_records = [r for r in capture.records if r.exc_info is not None]
            assert exc_records, "no exception was logged"
            assert any(
                "approve_and_disburse: SMS enqueue failed" in r.getMessage() for r in exc_records
            )


def test_create_run_swallows_sms_enqueue_failure(app, tenant, sms_enabled):
    """[113] If SMS enqueue raises, the shareout run is still created and
    the exception is logged (does not propagate to the caller).
    """
    setup = _setup(app, tenant)
    _add_savings(app, tenant, setup["cycle_id"], setup["member_ids"])
    _close_meeting(app, tenant, setup["meeting_id"])

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.classification import CycleStatus
            from app.tenants.group.models import GroupCycle

            cycle = db.session.get(GroupCycle, setup["cycle_id"])
            cycle.status = CycleStatus.CLOSING.value
            db.session.commit()

            capture = _LogCapture()
            app.logger.addHandler(capture)
            try:
                with patch.object(
                    SmsService,
                    "enqueue",
                    side_effect=RuntimeError("boom"),
                ):
                    run = ShareoutService.create_run(cycle, user=None)
            finally:
                app.logger.removeHandler(capture)

            db.session.commit()

            assert run.id is not None
            assert (
                SmsOutbox.query.filter_by(
                    template_code="shareout_computed",
                ).count()
                == 0
            )

            exc_records = [r for r in capture.records if r.exc_info is not None]
            assert exc_records, "no exception was logged"
            assert any(
                "ShareoutService.create_run: SMS enqueue failed" in r.getMessage()
                for r in exc_records
            )
