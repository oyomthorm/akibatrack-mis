"""Seeding/CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim. Import header is a superset of the pre-split
cli.py header (per-module trims are a follow-up cleanup).
"""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import click
from flask.cli import with_appcontext

from ..extensions import db

# ===== vsla-verify + seed-demo-vsla =====


@click.command("vsla-verify")
@click.option("--tenant", default="vsla-demo", help="VSLA tenant slug.")
@with_appcontext
def vsla_verify(tenant):
    """Verify VSLA consistency invariants for a tenant.

    Runs the full battery from ConsistencyService:
    cash flow chain, loan balance conservation, attendance coverage,
    absent-member entry amounts, fine states, fund aggregates.
    """
    from sqlalchemy import text as sa_text

    from ..core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
        set_tenant,
    )
    from ..platform.tenants.models import Tenant
    from ..tenants.group.services.consistency_service import (
        ConsistencyService,
    )

    t = Tenant.query.filter_by(slug=tenant).first()
    if t is None:
        click.echo(f"Tenant {tenant!r} not found.", err=True)
        raise SystemExit(1)
    if getattr(t, "edition", "sacco") != "group":
        click.echo(
            f"Tenant {tenant!r} is not a group edition " f"(edition={getattr(t, 'edition', '?')})",
            err=True,
        )
        raise SystemExit(1)

    set_platform_admin(True)
    db.session.execute(sa_text("SET LOCAL app.is_platform_admin = 'true'"))
    set_tenant(t)
    db.session.execute(sa_text(f"SET LOCAL app.current_tenant = {int(t.id)}"))

    try:
        report = ConsistencyService.verify(t.id)
    finally:
        clear_platform_admin()

    click.echo(f"== VSLA consistency — {t.slug!r} ==")
    for line in report.to_lines():
        click.echo(line)
    click.echo("")
    if report.ok:
        click.echo(f"PASS ({len(report.warnings)} warnings)")
    else:
        click.echo(f"FAIL ({len(report.errors)} errors, " f"{len(report.warnings)} warnings)")
        raise SystemExit(1)


def seed_demo_vsla(tenant, members, seed, history_days=0):
    """Populate a VSLA demo tenant with a rich mid-cycle dataset.

    20 members (default), 4 closed meetings with full operational
    history, 1 active meeting, 5 loans across all four states, 3
    fines across all three states, fund flows with a disbursement,
    positions filled, fine catalog populated.

    Safe to re-run: existing entities are preserved; use
    `flask demo-reset` for a clean slate.
    """
    from sqlalchemy import text as sa_text

    from ..core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
        set_tenant,
    )
    from ..platform.tenants.models import Tenant
    from ..tenants.group.classification import (
        CycleStatus,
        GroupError,
    )
    from ..tenants.group.models import (
        GroupAttendance,
        GroupCycle,
        GroupFineApplied,
        GroupFineCatalog,
        GroupLoan,
        GroupMeeting,
        GroupMeetingEntry,
        GroupPosition,
    )
    from ..tenants.group.services.attendance_service import AttendanceService
    from ..tenants.group.services.cashbox_service import CashboxService
    from ..tenants.group.services.cycle_service import CycleService
    from ..tenants.group.services.fine_service import FineService
    from ..tenants.group.services.fund_service import (
        SocialFundService,
        WelfareFundService,
    )
    from ..tenants.group.services.loan_service import GroupLoanService
    from ..tenants.group.services.meeting_service import MeetingService
    from ..tenants.identity.models import Role, User
    from ..tenants.members.models import Member
    from ..tenants.members.services.member_service import MemberService
    from ..tenants.organization.models import Branch

    rng = random.Random(seed)

    t = Tenant.query.filter_by(slug=tenant).first()
    if t is None:
        click.echo(
            f"VSLA tenant {tenant!r} not found. Run 'flask demo-reset' "
            f"or provision it via ProvisioningService first.",
            err=True,
        )
        raise SystemExit(1)

    click.echo(f"Seeding VSLA tenant {t.slug!r} (id={t.id})...")

    set_platform_admin(True)
    db.session.execute(sa_text("SET LOCAL app.is_platform_admin = 'true'"))
    set_tenant(t)
    db.session.execute(sa_text(f"SET LOCAL app.current_tenant = {int(t.id)}"))

    # --- 1. Branch ---
    branch = db.session.query(Branch).filter_by(tenant_id=t.id).first()
    if branch is None:
        branch = Branch(
            tenant_id=t.id,
            code="MAIN",
            name="Main Branch",
            active=True,
        )
        db.session.add(branch)
        db.session.flush()
    click.echo(f"  branch: {branch.code}")

    # --- 2. Officer users ---
    officers = {}
    for username, role_name, full_name in (
        ("admin", "group_chair", "Chair Officer"),
        ("secretary1", "group_secretary", "Secretary Officer"),
        ("treasurer1", "group_treasurer", "Treasurer Officer"),
    ):
        u = (
            db.session.query(User)
            .filter_by(
                tenant_id=t.id,
                username=username,
            )
            .first()
        )
        role = (
            db.session.query(Role)
            .filter_by(
                name=role_name,
                tenant_id=None,
            )
            .first()
        )
        if role is None:
            click.echo(f"  WARN: role {role_name!r} missing", err=True)
            continue
        if u is None:
            u = User(
                tenant_id=t.id,
                username=username,
                email=f"{username}@{t.slug}.local",
                full_name=full_name,
                role_id=role.id,
                active=True,
            )
            db.session.add(u)
        u.set_password("demo-password-1")
        u.role_id = role.id
        u.active = True
        u.deleted_at = None
        u.failed_logins = 0
        u.locked_until = None
        u.totp_secret = None
        officers[role_name] = u
    db.session.flush()
    admin = officers.get("group_chair")
    if admin is None:
        click.echo("  ERROR: could not create chair user", err=True)
        raise SystemExit(1)
    click.echo(f"  officers: {', '.join(officers.keys())}")

    # --- 3. Members (create new + activate pre-existing drafts) ---
    existing_count = db.session.query(Member).filter_by(tenant_id=t.id).count()
    to_create = max(0, members - existing_count)
    GIVEN = [
        "Sarah",
        "John",
        "Grace",
        "David",
        "Mary",
        "Moses",
        "Rebecca",
        "Joseph",
        "Esther",
        "Samuel",
        "Ruth",
        "Emmanuel",
        "Joyce",
        "Daniel",
        "Florence",
        "Isaac",
        "Peace",
        "Peter",
        "Betty",
        "Solomon",
    ]
    LAST = [
        "Nakato",
        "Mukasa",
        "Auma",
        "Okello",
        "Kyeyune",
        "Nabwire",
        "Ssemakula",
        "Achieng",
        "Byaruhanga",
        "Namatovu",
        "Tumusiime",
        "Kizza",
        "Wanyama",
        "Namuli",
        "Mugisha",
        "Aciro",
        "Kaggwa",
        "Nabukeera",
        "Ssentongo",
        "Lubega",
    ]
    for i in range(to_create):
        phone = f"+2567{rng.randint(10000000, 99999999)}"
        try:
            MemberService.create(
                tenant_id=t.id,
                actor_id=admin.id,
                data={
                    "first_name": GIVEN[(existing_count + i) % len(GIVEN)],
                    "last_name": LAST[(existing_count + i) % len(LAST)],
                    "phone": phone,
                    "date_of_birth": date(
                        1970 + ((existing_count + i) % 30),
                        (1 + ((existing_count + i) % 12)),
                        (1 + ((existing_count + i) % 28)),
                    ),
                    "gender": "female" if (existing_count + i) % 2 == 0 else "male",
                    "branch_id": branch.id,
                },
            )
        except Exception as exc:
            click.echo(f"    member skipped: {exc}")

    # MemberService.create returns status='draft'; VSLA members must
    # be 'active' to participate. Activate all drafts (covers both
    # fresh creates and any pre-existing drafts from prior runs).
    drafts = db.session.query(Member).filter_by(tenant_id=t.id, status="draft").all()
    for m in drafts:
        m.status = "active"
    db.session.flush()

    all_members = (
        db.session.query(Member)
        .filter_by(tenant_id=t.id, status="active")
        .order_by(Member.id)
        .all()
    )
    click.echo(f"  members: {len(all_members)}")
    if len(all_members) < 20:
        click.echo(
            f"  ERROR: demo requires 20 active members, "
            f"got {len(all_members)}. Run 'flask demo-reset --fresh' "
            f"for a clean slate.",
            err=True,
        )
        raise SystemExit(1)

    # --- 4. Cycle ---
    cycle = db.session.query(GroupCycle).filter_by(tenant_id=t.id).first()
    if cycle is None:
        today = date.today()
        _start_offset = 42 if history_days == 0 else history_days
        cycle = CycleService.create(
            label="Demo Cycle 2026",
            start_date=today - timedelta(days=_start_offset),
            end_date=today + timedelta(days=84),  # 12 weeks ahead
            share_price=Decimal("5000.00"),
            opening_cash=Decimal("0.00"),
            default_interest_rate=Decimal("0.10"),
            user=admin,
        )
        db.session.flush()
        click.echo(f"  cycle: #{cycle.cycle_number} ({cycle.status})")
    elif history_days > 0:
        # [vsla-history-reseed] s115: on re-seed the cycle is
        # idempotent-skip; --history-days is silently ignored
        # because start_date is frozen at creation. Warn so the
        # operator knows the requested depth did not apply. To
        # backdate an existing cycle, run demo-reset first.
        _today_w = date.today()
        _expected_start_w = _today_w - timedelta(days=history_days)
        _actual_delta_w = abs((cycle.start_date - _expected_start_w).days)
        if _actual_delta_w > 1:
            click.echo(
                f"  WARN: --history-days={history_days} requested "
                f"but cycle #{cycle.cycle_number} starts "
                f"{cycle.start_date.isoformat()} (expected "
                f"~{_expected_start_w.isoformat()}). To backdate, "
                f"run 'flask demo-reset' first.",
                err=True,
            )

    # --- 5. Positions ---
    existing_pos = db.session.query(GroupPosition).filter_by(cycle_id=cycle.id).count()
    if existing_pos == 0:
        for kind, member in (
            ("chair", all_members[0]),
            ("secretary", all_members[1]),
            ("treasurer", all_members[2]),
        ):
            db.session.add(
                GroupPosition(
                    tenant_id=t.id,
                    cycle_id=cycle.id,
                    position=kind,
                    member_id=member.id,
                    since_date=cycle.start_date,
                )
            )
        db.session.flush()
        click.echo("  positions: chair/secretary/treasurer")

    # --- 6. Start cycle -> meetings scheduled ---
    if cycle.status == CycleStatus.DRAFT.value:
        try:
            CycleService.start(cycle, user=admin)
            db.session.flush()
            click.echo("  cycle started; meetings scheduled")
        except GroupError as exc:
            click.echo(f"  ERROR starting cycle: {exc}", err=True)
            raise SystemExit(1)

    # --- 7. Fine catalog ---
    if db.session.query(GroupFineCatalog).filter_by(tenant_id=t.id).count() == 0:
        FineService.create_catalog(
            code="LATE",
            name="Late attendance",
            amount=Decimal("5000.00"),
            reason_type="late",
        )
        FineService.create_catalog(
            code="ABSENT",
            name="Absent (no apology)",
            amount=Decimal("10000.00"),
            reason_type="absent_no_apology",
        )
        FineService.create_catalog(
            code="EXCUSED",
            name="Absent (excused)",
            amount=Decimal("0.00"),
            reason_type="absent_with_apology",
        )
        db.session.flush()
        click.echo("  fine catalog: LATE, ABSENT, EXCUSED")

    # --- 8. Conduct meetings 1-4 with rich operational data ---
    # Savings amounts per member (varied, deterministic by index)
    SAVINGS = [
        1000,
        1500,
        1000,
        2000,
        1000,
        1500,
        1000,
        1000,
        1000,
        500,
        1000,
        1000,
        1500,
        1000,
        2000,
        1000,
        1000,
        500,
        1500,
        1000,
    ]
    SOCIAL_PER_MEMBER = Decimal("100.00")
    WELFARE_PER_MEMBER = Decimal("50.00")
    # [vsla-history-loans-b] s114: history-mode cohort loan constants.
    # term=1, principal 1000, rate 10% (cycle default) -> repayment 1001.92,
    # mirrors baseline L1 (m1 disburse, m2 repay).
    _HIST_COHORT_FIRST = 5  # first cohort disbursement meeting
    _HIST_COHORT_SPACING = 3  # meetings between cohort starts
    _HIST_COHORT_PRINCIPAL = Decimal("1000.00")
    _HIST_COHORT_TERM = 1
    _HIST_COHORT_REPAY_AMT = Decimal("1001.92")
    _HIST_COHORT_ROTATION = (
        (0, 1, 2),
        (8, 9, 10),
        (11, 12, 13),
        (14, 15, 16),
        (17, 18, 19),
    )

    def _attendance(m_idx, i):
        """Attendance status for member i at meeting m_idx (1-based)."""
        exceptions = {
            (1, 10): "late",
            (2, 11): "late",
            (3, 12): "absent_with_apology",
            (3, 13): "absent_no_apology",
        }
        return exceptions.get((m_idx, i), "present")

    # Loan refs held across meetings
    L1 = None  # member 3, disburse m1, repay m2, closed
    L2 = None  # member 4, disburse m2, partial repay m4, active
    L3 = None  # member 5, disburse m3, no repay, active
    L5 = None  # member 7, disburse m1, written off m3

    meetings = (
        db.session.query(GroupMeeting)
        .filter_by(cycle_id=cycle.id)
        .order_by(GroupMeeting.meeting_number)
        .all()
    )
    if len(meetings) < 5:
        click.echo(
            f"  ERROR: expected >= 5 meetings, got {len(meetings)}",
            err=True,
        )
        raise SystemExit(1)

    if history_days == 0:
        _loop_meetings = meetings[:4]
    else:
        _today2 = date.today()
        _loop_meetings = [m for m in meetings if m.scheduled_at.date() < _today2]

    _hist_cohort_loans: dict = {}
    for m_idx, meeting in enumerate(_loop_meetings, start=1):
        if meeting.status != "scheduled":
            continue  # idempotency on retry

        MeetingService.start(meeting, held_at=meeting.scheduled_at, user=admin)
        db.session.flush()

        # Attendance (auto-fires fines for late/absent_no_apology)
        for i, m in enumerate(all_members):
            AttendanceService.mark(
                meeting,
                m,
                _attendance(m_idx, i),
                user=admin,
            )
        db.session.flush()

        # Entries (savings + fund contributions + fines + loan flows)
        for i, m in enumerate(all_members):
            # I14: absent members pay nothing this meeting
            att_status = _attendance(m_idx, i)
            is_absent = att_status.startswith("absent")
            if is_absent:
                savings_val = Decimal("0")
                social_val = Decimal("0")
                welfare_val = Decimal("0")
            else:
                savings_val = Decimal(str(SAVINGS[i] if i < len(SAVINGS) else 1000))
                social_val = SOCIAL_PER_MEMBER
                welfare_val = WELFARE_PER_MEMBER
            e = GroupMeetingEntry(
                tenant_id=t.id,
                meeting_id=meeting.id,
                member_id=m.id,
                savings_amount=savings_val,
                social_contribution=social_val,
                welfare_contribution=welfare_val,
            )
            # Fine collected this meeting
            if (m_idx, i) == (2, 11):
                e.fine_amount = Decimal("5000.00")  # F2 LATE fine paid
            # Loan repayments
            if (m_idx, i) == (2, 3):
                e.loan_repayment_amount = Decimal("1001.92")  # L1
            elif (m_idx, i) == (4, 4):
                e.loan_repayment_amount = Decimal("1000.00")  # L2 partial
            # Loan disbursements
            if (m_idx, i) == (1, 3):
                e.loan_taken_amount = Decimal("1000.00")  # L1
            elif (m_idx, i) == (1, 7):
                e.loan_taken_amount = Decimal("500.00")  # L5
            elif (m_idx, i) == (2, 4):
                e.loan_taken_amount = Decimal("2000.00")  # L2
            elif (m_idx, i) == (3, 5):
                e.loan_taken_amount = Decimal("1500.00")  # L3
            db.session.add(e)
        db.session.flush()

        # Loan operations
        if m_idx == 1:
            L1 = GroupLoanService.create(
                cycle=cycle,
                member=all_members[3],
                principal=Decimal("1000.00"),
                term_meetings=1,
                purpose_text="School fees for two children",
                user=admin,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(
                L1,
                meeting=meeting,
                user=admin,
            )
            L5 = GroupLoanService.create(
                cycle=cycle,
                member=all_members[7],
                principal=Decimal("500.00"),
                term_meetings=1,
                purpose_text="Emergency medical expense",
                user=admin,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(
                L5,
                meeting=meeting,
                user=admin,
            )
        elif m_idx == 2:
            L2 = GroupLoanService.create(
                cycle=cycle,
                member=all_members[4],
                principal=Decimal("2000.00"),
                term_meetings=2,
                purpose_text="Restocking inventory for small shop",
                user=admin,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(
                L2,
                meeting=meeting,
                user=admin,
            )
            if L1 is not None:
                GroupLoanService.repay(
                    L1,
                    amount=Decimal("1001.92"),
                    meeting=meeting,
                    user=admin,
                )
        elif m_idx == 3:
            L3 = GroupLoanService.create(
                cycle=cycle,
                member=all_members[5],
                principal=Decimal("1500.00"),
                term_meetings=1,
                purpose_text="Farming inputs for the season",
                user=admin,
            )
            db.session.flush()
            GroupLoanService.approve_and_disburse(
                L3,
                meeting=meeting,
                user=admin,
            )
            if L5 is not None:
                GroupLoanService.write_off(
                    L5,
                    reason="Business failed after medical emergency",
                    user=admin,
                )
        elif m_idx == 4:
            if L2 is not None:
                GroupLoanService.repay(
                    L2,
                    amount=Decimal("1000.00"),
                    meeting=meeting,
                    user=admin,
                )
        elif history_days > 0 and m_idx >= _HIST_COHORT_FIRST:
            _cohort_offset = m_idx - _HIST_COHORT_FIRST
            _cohort_pos = _cohort_offset % _HIST_COHORT_SPACING
            _cohort_idx = _cohort_offset // _HIST_COHORT_SPACING
            if _cohort_idx < len(_HIST_COHORT_ROTATION):
                _cohort_members = _HIST_COHORT_ROTATION[_cohort_idx]
                if _cohort_pos == 0:
                    # Disbursement meeting: 3 new loans, one per cohort member
                    _cohort_loans_now = []
                    for _mi in _cohort_members:
                        _loan = GroupLoanService.create(
                            cycle=cycle,
                            member=all_members[_mi],
                            principal=_HIST_COHORT_PRINCIPAL,
                            term_meetings=_HIST_COHORT_TERM,
                            purpose_text=(f"History cohort {_cohort_idx + 1} -- member {_mi}"),
                            user=admin,
                        )
                        db.session.flush()
                        GroupLoanService.approve_and_disburse(
                            _loan,
                            meeting=meeting,
                            user=admin,
                        )
                        _cohort_loans_now.append(_loan)
                        _entry = GroupMeetingEntry.query.filter_by(
                            tenant_id=t.id,
                            meeting_id=meeting.id,
                            member_id=all_members[_mi].id,
                        ).first()
                        if _entry is not None:
                            _entry.loan_taken_amount = _HIST_COHORT_PRINCIPAL
                    _hist_cohort_loans[_cohort_idx] = _cohort_loans_now
                elif _cohort_pos == 1 and _cohort_idx in _hist_cohort_loans:
                    # Repayment meeting: repay each cohort loan in full (term=1)
                    for _mi, _loan in zip(
                        _cohort_members, _hist_cohort_loans[_cohort_idx], strict=False
                    ):
                        GroupLoanService.repay(
                            _loan,
                            amount=_HIST_COHORT_REPAY_AMT,
                            meeting=meeting,
                            user=admin,
                        )
                        _entry = GroupMeetingEntry.query.filter_by(
                            tenant_id=t.id,
                            meeting_id=meeting.id,
                            member_id=all_members[_mi].id,
                        ).first()
                        if _entry is not None:
                            _entry.loan_repayment_amount = _HIST_COHORT_REPAY_AMT
        db.session.flush()

        # Fund contributions (aggregate per meeting).
        # I20: fund_tx aggregate must match per-member entry sum.
        # Absent members contribute 0, so exclude them from the count.
        n_present = sum(
            1 for i in range(len(all_members)) if not _attendance(m_idx, i).startswith("absent")
        )
        SocialFundService.contribute(
            cycle=cycle,
            member=None,
            meeting=meeting,
            amount=(SOCIAL_PER_MEMBER * n_present),
            reason=f"Aggregate social contributions meeting {m_idx}",
            user=admin,
        )
        WelfareFundService.contribute(
            cycle=cycle,
            member=None,
            meeting=meeting,
            amount=(WELFARE_PER_MEMBER * n_present),
            reason=f"Aggregate welfare contributions meeting {m_idx}",
            user=admin,
        )
        # One welfare disbursement at meeting 3
        if m_idx == 3:
            WelfareFundService.disburse(
                cycle=cycle,
                member=None,
                meeting=meeting,
                amount=Decimal("500.00"),
                reason="Funeral support for member Joseph Mukasa's family",
                user=admin,
            )
        db.session.flush()

        # Fine state updates (post-creation, since auto-fired)
        if m_idx == 1:
            f1 = GroupFineApplied.query.filter_by(
                tenant_id=t.id,
                meeting_id=meeting.id,
                member_id=all_members[10].id,
            ).first()
            if f1 and not f1.waived:
                try:
                    FineService.waive(
                        f1,
                        user=admin,
                        reason="Medical emergency, approved by committee",
                    )
                except GroupError as exc:
                    click.echo(f"    waive skipped: {exc}")
        elif m_idx == 2:
            f2 = GroupFineApplied.query.filter_by(
                tenant_id=t.id,
                meeting_id=meeting.id,
                member_id=all_members[11].id,
            ).first()
            if f2 and not f2.waived and f2.settled_at is None:
                f2.settled_at = datetime.now(UTC).replace(tzinfo=None)
        db.session.flush()

        # Close with balanced cash
        expected = CashboxService.compute_expected(meeting)
        MeetingService.close(meeting, physical=expected, user=admin)
        db.session.flush()
        click.echo(
            f"  meeting {m_idx}: closed "
            f"(cash={expected}, "
            f"{len(all_members)} attendance rows)"
        )

    # --- 9. Meeting 5: active ---
    m5 = meetings[4]
    if m5.status == "scheduled":
        MeetingService.start(m5, user=admin)
        db.session.flush()
        click.echo(f"  meeting 5: active (cash_opening={m5.cash_opening})")

    # --- 10. Pending loan for UI ---
    existing_loans = db.session.query(GroupLoan).filter_by(cycle_id=cycle.id).count()
    # [vsla-history-loans-b] s114: at history_days>0 cohort loans inflate
    # existing_loans, breaking the "< 5" check. L4 is the only loan that
    # stays in pending state past the loop -- detect by that invariant.
    if history_days == 0:
        _l4_needed = existing_loans < 5
    else:
        _l4_needed = (
            db.session.query(GroupLoan.id).filter_by(cycle_id=cycle.id, status="pending").first()
            is None
        )
    if _l4_needed:
        L4 = GroupLoanService.create(
            cycle=cycle,
            member=all_members[6],
            principal=Decimal("1000.00"),
            term_meetings=2,
            purpose_text="Business expansion - awaiting approval at meeting 5",
            user=admin,
        )
        db.session.flush()
        click.echo(
            f"  loan #{L4.id}: pending (member 7, 1000 UGX, awaiting " f"approval at meeting 5)"
        )

    db.session.commit()
    clear_platform_admin()

    # --- 11. Verify ---
    member_total = db.session.query(Member).filter_by(tenant_id=t.id, status="active").count()
    m_closed = db.session.query(GroupMeeting).filter_by(cycle_id=cycle.id, status="closed").count()
    m_active = db.session.query(GroupMeeting).filter_by(cycle_id=cycle.id, status="active").count()
    m_sched = (
        db.session.query(GroupMeeting).filter_by(cycle_id=cycle.id, status="scheduled").count()
    )
    loan_closed = db.session.query(GroupLoan).filter_by(cycle_id=cycle.id, status="closed").count()
    loan_active = db.session.query(GroupLoan).filter_by(cycle_id=cycle.id, status="active").count()
    loan_pending = (
        db.session.query(GroupLoan).filter_by(cycle_id=cycle.id, status="pending").count()
    )
    loan_wo = db.session.query(GroupLoan).filter_by(cycle_id=cycle.id, status="written_off").count()
    fine_waived = db.session.query(GroupFineApplied).filter_by(tenant_id=t.id, waived=True).count()
    fine_settled = (
        db.session.query(GroupFineApplied)
        .filter(
            GroupFineApplied.tenant_id == t.id,
            GroupFineApplied.settled_at.isnot(None),
        )
        .count()
    )
    fine_outstanding = (
        db.session.query(GroupFineApplied)
        .filter(
            GroupFineApplied.tenant_id == t.id,
            GroupFineApplied.waived.is_(False),
            GroupFineApplied.settled_at.is_(None),
        )
        .count()
    )
    att_total = db.session.query(GroupAttendance).filter_by(tenant_id=t.id).count()
    social_bal = SocialFundService.balance(cycle)
    welfare_bal = WelfareFundService.balance(cycle)
    cash_box = (
        db.session.query(GroupMeeting)
        .filter_by(cycle_id=cycle.id, status="closed")
        .order_by(GroupMeeting.meeting_number.desc())
        .first()
    )
    last_cash = cash_box.cash_closing_physical if cash_box else 0

    click.echo("")
    click.echo("VSLA verification:")
    click.echo(f"  members:         {member_total}")
    click.echo(f"  cycle:           #{cycle.cycle_number} ({cycle.status})")
    click.echo(
        f"  meetings:        {len(meetings)} total, "
        f"{m_closed} closed, {m_active} active, {m_sched} scheduled"
    )
    click.echo(f"  attendance rows: {att_total}")
    click.echo(
        f"  loans:           {loan_closed} closed, {loan_active} active, "
        f"{loan_pending} pending, {loan_wo} written_off"
    )
    click.echo(
        f"  fines:           {fine_waived} waived, "
        f"{fine_settled} settled, {fine_outstanding} outstanding"
    )
    click.echo(f"  social fund:     {social_bal}")
    click.echo(f"  welfare fund:    {welfare_bal}")
    click.echo(f"  cashbox at m4:   {last_cash}")
    click.echo("")
    click.echo(f"Login: http://127.0.0.1:8000/auth/login?__tenant={t.slug}")
    click.echo("  admin / demo-password-1 (chair)")
    click.echo("  secretary1 / demo-password-1")
    click.echo("  treasurer1 / demo-password-1")
