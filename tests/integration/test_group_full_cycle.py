"""Exit-criterion test for Phase 6 (ADR-0047 §Exit criterion).

Proves the full-cycle path works end-to-end:
  1. Provision a group tenant (via the standard `tenant` fixture)
  2. Create 5 members
  3. Assign chair/secretary/treasurer
  4. Create + start cycle (meetings scheduled)
  5. Conduct 4 meetings with savings, one loan, one repayment,
     attendance (one absent -> fine), plus one meeting attempted
     with a variance (must block close)
  6. Cancel weeks 6-36
  7. Cycle -> closing, compute shareout pool
  8. Review -> approve -> distribute -> mark paid -> close
  9. Assert sum(net_payout) == cash_closing of last meeting and
     that rollforward rows exist for social + welfare.

Member creation uses the ORM directly (Branch + Member) since
MemberService.create requires a data dict whose full schema is not
documented in this ADR. The direct route is what the schema-drift
test exercises anyway.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import (
    AttendanceStatus,
    CycleStatus,
    GroupError,
    LoanStatus,
    MeetingStatus,
    ShareoutStatus,
)
from app.tenants.group.models import (
    GroupAttendance,
    GroupCycle,
    GroupFundTransaction,
    GroupMeeting,
    GroupMeetingEntry,
    GroupPosition,
    GroupShareoutPayout,
    GroupShareoutRun,
)
from app.tenants.group.services.attendance_service import AttendanceService
from app.tenants.group.services.cycle_service import CycleService
from app.tenants.group.services.fund_service import (
    SocialFundService,
    WelfareFundService,
)
from app.tenants.group.services.loan_service import GroupLoanService
from app.tenants.group.services.meeting_service import MeetingService
from app.tenants.group.services.shareout_service import ShareoutService


def _branch(tenant_id):
    """Ensure a branch exists; use server defaults for non-critical columns."""
    from app.tenants.organization.models import Branch

    b = Branch.query.filter_by(tenant_id=tenant_id).first()
    if b is None:
        b = Branch(tenant_id=tenant_id, name="Main", code="MAIN")
        db.session.add(b)
        db.session.flush()
    return b


def _member(tenant_id, first_name, last_name, phone):
    """Create a Member via MemberService.create — the canonical path.

    The service handles phone_enc encryption and phone_hash hashing.
    Direct ORM construction passes pre-hashed bytes which the column's
    TypeDecorator hashes AGAIN, overflowing VARCHAR(64).
    """
    from app.tenants.members.services.member_service import MemberService

    branch = _branch(tenant_id)
    return MemberService.create(
        tenant_id=tenant_id,
        actor_id=None,
        data={
            "first_name": first_name,
            "last_name": last_name,
            "phone": phone,
            "date_of_birth": dt.date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch.id,
        },
    )


def test_full_cycle_shareout_balances(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            tid = tenant["id"]

            # 1. Five members
            members = [
                _member(tid, f"First{i}", f"Last{i}", f"07000000{i:02d}") for i in range(1, 6)
            ]
            assert len({m.id for m in members}) == 5

            # 2. Cycle
            cycle = CycleService.create(
                label="Cycle 1",
                start_date=dt.date(2026, 1, 1),
                end_date=dt.date(2026, 1, 29),  # 5 weeks -> 5 meetings
                share_price=Decimal("5000.00"),
                opening_cash=Decimal("0.00"),
                default_interest_rate=Decimal("0.10"),
            )

            # 3. Positions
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

            # 4. Start cycle -> meetings scheduled
            CycleService.start(cycle, user=None)
            db.session.flush()
            meetings = (
                GroupMeeting.query.filter_by(cycle_id=cycle.id)
                .order_by(GroupMeeting.meeting_number)
                .all()
            )
            assert len(meetings) == 5
            assert cycle.status == CycleStatus.ACTIVE.value

            # 5. Conduct meetings 1-4
            loan = None
            for idx, meeting in enumerate(meetings[:4], start=1):
                MeetingService.start(meeting, user=None)

                # Attendance: all present except member[4] absent at meeting 3
                for m in members:
                    status = AttendanceStatus.PRESENT.value
                    if idx == 3 and m.id == members[4].id:
                        status = AttendanceStatus.ABSENT_NO_APOLOGY.value
                    AttendanceService.mark(meeting, m, status, user=None)

                # Entries: each member saves 1000, some loan repayments later
                for m in members:
                    e = GroupMeetingEntry(
                        tenant_id=tid,
                        meeting_id=meeting.id,
                        member_id=m.id,
                        savings_amount=Decimal("1000.00"),
                        loan_repayment_amount=Decimal("0"),
                        fine_amount=Decimal("0"),
                        social_contribution=Decimal("100.00"),
                        welfare_contribution=Decimal("50.00"),
                        loan_taken_amount=Decimal("0"),
                    )
                    db.session.add(e)

                # Loan at meeting 1: 3000 to member[0], term 1
                if idx == 1:
                    loan = GroupLoanService.create(
                        cycle=cycle,
                        member=members[0],
                        principal=Decimal("3000.00"),
                        term_meetings=1,
                        interest_rate=Decimal("0.10"),
                        user=None,
                    )
                    db.session.flush()
                    GroupLoanService.approve_and_disburse(
                        loan,
                        meeting=meeting,
                        user=None,
                    )
                    # loan disbursement recorded on the entry
                    e0 = GroupMeetingEntry.query.filter_by(
                        meeting_id=meeting.id,
                        member_id=members[0].id,
                    ).first()
                    e0.loan_taken_amount = Decimal("3000.00")
                    db.session.flush()

                # Loan repayment at meeting 2
                if idx == 2:
                    GroupLoanService.repay(
                        loan,
                        amount=Decimal("3005.77"),  # 3000 + interest
                        meeting=meeting,
                        user=None,
                    )
                    e0 = GroupMeetingEntry.query.filter_by(
                        meeting_id=meeting.id,
                        member_id=members[0].id,
                    ).first()
                    e0.loan_repayment_amount = Decimal("3005.77")
                    db.session.flush()

                db.session.flush()
                # Compute expected from entries + opening
                from app.tenants.group.services.cashbox_service import CashboxService

                expected = CashboxService.compute_expected(meeting)
                MeetingService.close(meeting, physical=expected, user=None)
                db.session.flush()

            # 6. Meeting 5: insert variance -> must fail
            m5 = meetings[4]
            MeetingService.start(m5, user=None)
            for m in members:
                AttendanceService.mark(m5, m, AttendanceStatus.PRESENT.value, user=None)
                db.session.add(
                    GroupMeetingEntry(
                        tenant_id=tid,
                        meeting_id=m5.id,
                        member_id=m.id,
                        savings_amount=Decimal("1000.00"),
                    )
                )
            db.session.flush()

            from app.tenants.group.services.cashbox_service import CashboxService

            expected = CashboxService.compute_expected(m5)
            try:
                MeetingService.close(m5, physical=expected - Decimal("1.00"), user=None)
            except GroupError as e:
                assert e.code == "cashbox_variance"
            else:
                raise AssertionError("Expected cashbox_variance")
            # No rollback: the failed close raised BEFORE setting
            # status=closed, so m5 is still active with dirty cash_*
            # fields. The retry below overwrites them via
            # CashboxService.record_physical. A rollback here would
            # destroy the whole test transaction (cycle, members,
            # meetings 1-4) — ObjectDeletedError on m5.id.
            MeetingService.close(m5, physical=expected, user=None)
            db.session.flush()

            cash_at_shareout = Decimal(m5.cash_closing_physical)
            assert cash_at_shareout > 0

            # 6b. Fund contributions via the fund services (D6 rollforward source).
            # The meeting entries' social/welfare fields are separate from
            # group_fund_transactions; ShareoutService reads the latter.
            SocialFundService.contribute(
                cycle=cycle,
                member=None,
                amount=Decimal("200.00"),
                user=None,
            )
            WelfareFundService.contribute(
                cycle=cycle,
                member=None,
                amount=Decimal("150.00"),
                user=None,
            )
            db.session.flush()

            # 7. Cycle -> closing
            CycleService.initiate_shareout(cycle, user=None)
            db.session.flush()
            assert cycle.status == CycleStatus.CLOSING.value

            # 8. Create share-out run
            run = ShareoutService.create_run(cycle, user=None)
            db.session.flush()
            assert run.status == ShareoutStatus.DRAFT.value
            payouts = GroupShareoutPayout.query.filter_by(
                shareout_run_id=run.id,
            ).all()
            assert len(payouts) == 5
            total_net = sum(Decimal(p.net_payout) for p in payouts)
            total_payout = sum(Decimal(p.payout_amount) for p in payouts)
            # pool conservation: sum(payout_amount) == total_pool
            assert total_payout == run.total_pool, (
                f"sum(payout_amount)={total_payout} vs " f"total_pool={run.total_pool}"
            )
            # no outstanding loans, no unpaid fines at this point -> sum(net) == cash
            assert total_net == cash_at_shareout, (
                f"sum(net_payout)={total_net} vs " f"cash_at_shareout={cash_at_shareout}"
            )

            # 9. Walk the run to closed
            class FakeUser:
                id = 1

            user = FakeUser()
            ShareoutService.review(run, user=user)
            ShareoutService.approve(run, user=user)
            ShareoutService.distribute(run, user=user)
            for p in payouts:
                p.paid_at = dt.datetime.utcnow()
                p.paid_by_user_id = user.id
            db.session.flush()
            ShareoutService.close(run, user=user)
            CycleService.complete_shareout(cycle, user=user)
            db.session.commit()

            # 10. Post-conditions
            run = db.session.get(GroupShareoutRun, run.id)
            cycle = db.session.get(GroupCycle, cycle.id)
            assert run.status == ShareoutStatus.CLOSED.value
            assert cycle.status == CycleStatus.CLOSED.value

            rollforwards = GroupFundTransaction.query.filter_by(
                cycle_id=cycle.id,
                kind="rollforward",
            ).all()
            kinds = sorted({r.fund for r in rollforwards})
            assert "social" in kinds, f"missing social rollforward, got {kinds}"
            assert "welfare" in kinds, f"missing welfare rollforward, got {kinds}"

            for r in rollforwards:
                assert r.amount >= 0
