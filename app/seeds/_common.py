"""Shared seeding helpers extracted from app/cli.py ([92a], 2026-11-08).

The 8 functions below were module-level private helpers in app/cli.py
(L3675-L4723 as of ea36904). This module is the canonical home;
app/cli.py imports them by name. Nothing else should import from here.

Design: docs/debt/92-cli-seeds-split.md, phase [92a].

Lazy imports were rewritten from relative (from .X) to absolute
(from app.X) during extraction because the dot in "from .X" resolves
relative to the *containing package*, not the app root. In app/cli.py,
"." meant "app"; in app/seeds/_common.py, "." would mean "app.seeds".
Absolute form works in both places; prefer absolute for new code.
"""

from datetime import UTC, datetime
from decimal import Decimal

import click

from app.extensions import db


def _seed_cash_and_bank_lifecycle(tenant_id, staff, session):
    """Add cash movements and a bank statement import (open item 15, Phase 2).

    Cash block: 3 movements on the open session so the close-with-variance
    flow has data to exercise. Net +135,000.00 across 2 deposits and 1
    disbursement.

    Bank block: import one 5-row CSV into the first active bank account.
    Lines are left unmatched - that is a valid reconciliation demo state
    showing "imported, awaiting match".

    Both blocks are idempotent: cash skips if any movement exists on the
    session; bank skips if any import exists for the tenant.

    Cash movements use source_kind="demo_seed". The column is nullable
    per the model, so no FK dependency is created.
    """
    from datetime import date, timedelta
    from decimal import Decimal

    from app.tenants.accounting.models import BankAccount
    from app.tenants.bank.models import BankStatementImport
    from app.tenants.bank.services import importer_service
    from app.tenants.cash.models import CashMovement
    from app.tenants.cash.services import movement_service

    # ---- Cash block ----
    if session is None:
        click.echo("  cash lifecycle: skipped (no open session)")
    else:
        existing = (
            db.session.query(CashMovement.id)
            .filter_by(tenant_id=tenant_id, session_id=session.id)
            .first()
        )
        if existing is not None:
            click.echo("  cash lifecycle: skipped (movements already exist)")
        else:
            actor = staff.get("teller1")
            actor_id = actor.id if actor is not None else None
            try:
                movement_service.record_in(
                    session_id=session.id,
                    amount=Decimal("120000.00"),
                    actor_id=actor_id,
                    source_kind="demo_seed",
                    notes="Demo: savings deposit batch",
                )
                movement_service.record_in(
                    session_id=session.id,
                    amount=Decimal("45000.00"),
                    actor_id=actor_id,
                    source_kind="demo_seed",
                    notes="Demo: loan repayment cash-in",
                )
                movement_service.record_out(
                    session_id=session.id,
                    amount=Decimal("30000.00"),
                    actor_id=actor_id,
                    source_kind="demo_seed",
                    notes="Demo: cash disbursement to member",
                )
                db.session.commit()
                click.echo(
                    f"  cash lifecycle: 3 movements on session #{session.id} (net +135000.00)"
                )
            except Exception as exc:
                db.session.rollback()
                click.echo(f"  cash lifecycle: skipped: {exc}")

    # ---- Bank block ----
    if db.session.query(BankStatementImport.id).filter_by(tenant_id=tenant_id).first() is not None:
        click.echo("  bank lifecycle: skipped (imports already exist)")
        return

    bank = (
        db.session.query(BankAccount)
        .filter_by(tenant_id=tenant_id, active=True)
        .order_by(BankAccount.id)
        .first()
    )
    if bank is None:
        click.echo("  bank lifecycle: skipped (no active bank account)")
        return

    actor = staff.get("admin")
    actor_id = actor.id if actor is not None else None

    today = date.today()
    csv_rows = [
        ["Date", "Description", "Debit", "Credit"],
        [(today - timedelta(days=25)).isoformat(), "Opening deposit", "", "500000.00"],
        [(today - timedelta(days=20)).isoformat(), "Member repayment batch", "", "180000.00"],
        [(today - timedelta(days=15)).isoformat(), "Bank charges", "15000.00", ""],
        [(today - timedelta(days=10)).isoformat(), "Loan disbursement to member", "300000.00", ""],
        [(today - timedelta(days=5)).isoformat(), "Cash deposit from teller", "", "250000.00"],
    ]
    csv_lines = [",".join(str(c) for c in row) for row in csv_rows]
    csv_text = "\n".join(csv_lines) + "\n"
    csv_bytes = csv_text.encode("utf-8")

    try:
        imp = importer_service.import_csv(
            tenant_id=tenant_id,
            bank_account_id=bank.id,
            filename=f"demo-statement-{today.isoformat()}.csv",
            content_bytes=csv_bytes,
            actor_id=actor_id,
            opening_balance=None,
            closing_balance=None,
        )
        db.session.commit()
        click.echo(f"  bank lifecycle: imported statement #{imp.id} into account #{bank.id}")
    except Exception as exc:
        db.session.rollback()
        click.echo(f"  bank lifecycle: skipped: {exc}")


# ===========================================================================
# Loan lifecycle seeder (open item 15, Phase 1)
# ===========================================================================


def _seed_loan_lifecycle(tenant_id, staff):
    """Walk 2 applications through to disbursed loans (open item 15).

    Source applications:
      - App 3 (submitted EMERG): tier check -> review if large -> approve
        -> disburse -> 40% repayment. Result: active loan with real balance.
      - App 1 (draft small EMERG): submit -> approve -> disburse -> full
        repayment. Result: closed loan.

    Idempotent: skips if any Loan exists for the tenant. Requires
    manager1 as approver (applications were created by admin; the
    self-approval guard blocks admin). App 4 (submitted large BUSINESS)
    is left untouched - the review step is a separate demo concern.

    Uses the same service layer the UI uses, matching the philosophy
    of _seed_loan_applications: a service bug surfaces here during
    seeding rather than during a UI click.

    Failure handling: each loan block catches its own exception and
    logs a warning. A failed block leaves the parent application in
    whatever state the services transitioned it to; the demo just
    has fewer loans.
    """
    from datetime import date, timedelta
    from decimal import Decimal

    from app.tenants.loans.models import Loan, LoanApplication, LoanProduct
    from app.tenants.loans.services import (
        application_service,
        approval_service,
        loan_service,
        repayment_service,
    )

    # Idempotency: skip if any loan exists for the tenant.
    if db.session.query(Loan.id).filter_by(tenant_id=tenant_id).first() is not None:
        click.echo("  loan lifecycle: skipped (loans already exist)")
        return

    admin = staff.get("admin")
    manager = staff.get("manager1")
    if admin is None or manager is None:
        click.echo("  loan lifecycle: skipped (missing admin/manager1)")
        return

    emerg = db.session.query(LoanProduct).filter_by(tenant_id=tenant_id, code="EMERG").first()
    if emerg is None:
        click.echo("  loan lifecycle: skipped (EMERG product missing)")
        return

    submitted_app = (
        db.session.query(LoanApplication)
        .filter_by(tenant_id=tenant_id, status="submitted", product_id=emerg.id)
        .first()
    )
    draft_app = (
        db.session.query(LoanApplication)
        .filter_by(tenant_id=tenant_id, status="draft", product_id=emerg.id)
        .first()
    )

    today = date.today()

    # --- Active loan (App 3: submitted EMERG) ---
    if submitted_app is not None:
        try:
            # Submitted apps at large tier must pass through review
            # before approval (ADR-0032 §D3). tier_for() uses the
            # threshold snapshot frozen at submit time; for EMERG this
            # can classify as large depending on requested amount.
            tier = approval_service.tier_for(submitted_app)
            if tier == approval_service.TIER_LARGE:
                application_service.review(submitted_app, actor_id=manager.id)
            application_service.approve(submitted_app, actor=manager)
            active_loan = loan_service.create_from_application(
                submitted_app,
                actor_id=manager.id,
            )
            loan_service.disburse(
                active_loan,
                disbursement_date=today - timedelta(days=15),
                first_due_date=today + timedelta(days=15),
                actor_id=manager.id,
            )
            partial = (active_loan.balance_principal * Decimal("0.40")).quantize(Decimal("0.01"))
            repayment_service.post(
                active_loan,
                amount=partial,
                posting_date=today,
                actor_id=manager.id,
            )
            db.session.commit()
            click.echo(
                f"  loan lifecycle: active loan #{active_loan.id} "
                f"(tier={tier}, principal={active_loan.principal}, "
                f"repaid={partial}, remaining={active_loan.balance_principal})"
            )
        except Exception as exc:
            db.session.rollback()
            click.echo(f"  loan lifecycle: active loan skipped: {exc}")

    # --- Closed loan (App 1: draft small EMERG) ---
    if draft_app is not None:
        try:
            application_service.submit(draft_app, actor_id=admin.id)
            application_service.approve(draft_app, actor=manager)
            closed_loan = loan_service.create_from_application(
                draft_app,
                actor_id=manager.id,
            )
            loan_service.disburse(
                closed_loan,
                disbursement_date=today - timedelta(days=90),
                first_due_date=today - timedelta(days=60),
                actor_id=manager.id,
            )
            repayment_service.post(
                closed_loan,
                amount=closed_loan.balance_principal,
                posting_date=today,
                actor_id=manager.id,
            )
            db.session.commit()
            click.echo(
                f"  loan lifecycle: closed loan #{closed_loan.id} "
                f"(principal={closed_loan.principal})"
            )
        except Exception as exc:
            db.session.rollback()
            click.echo(f"  loan lifecycle: closed loan skipped: {exc}")


# ===========================================================================
# Module-level helpers used by `demo-reset`
# ===========================================================================


def _reset_platform():
    """Delete and re-seed platform data.

    Wipes every tenant and its data using a single
    ``TRUNCATE TABLE tenants CASCADE``. TRUNCATE bypasses RLS and
    cascades through every FK pointing at tenants, so no manual table
    list, no FK order, no RLS disable/re-enable dance.

    Then re-seeds roles, plans, and the platform admin user.
    """
    from app.core.tenancy.context import (
        clear_all,
        clear_platform_admin,
        set_platform_admin,
    )

    clear_all()
    set_platform_admin(True)
    try:
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET app.current_tenant = '0'")
                cur.execute("SET app.is_platform_admin = 'true'")
                # TRUNCATE CASCADE: truncates tenants plus every table
                # with an FK to tenants. TRUNCATE requires ownership
                # (the sacco migration user owns everything) and is not
                # subject to RLS.
                cur.execute("TRUNCATE TABLE tenants CASCADE")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        finally:
            conn.close()
    finally:
        clear_platform_admin()

    # TRUNCATE bypassed the ORM; invalidate any cached state.
    db.session.expire_all()

    from app.platform.plans.services.plan_service import PlanService
    from app.tenants.identity.services.role_service import RoleService

    RoleService.ensure_system_roles()
    PlanService.seed_defaults()
    click.echo("  platform data reset (roles, plans)")

    from app.tenants.identity.models import Role, User

    role = Role.query.filter_by(
        name="platform_admin",
        tenant_id=None,
    ).first()
    if role is None:
        click.echo(
            "  platform_admin role missing — check RoleService",
            err=True,
        )
        return

    u = User(
        tenant_id=None,
        username="platadmin",
        email="platadmin@sacco.local",
        full_name="Platform Administrator",
        role_id=role.id,
        active=True,
    )
    u.set_password("demo-password-1")
    db.session.add(u)
    db.session.commit()
    click.echo("  platform admin: platadmin / demo-password-1")


def _ensure_tenant(slug, password, edition="sacco"):
    """Ensure the demo tenant exists and is active.

    Provisions if missing; resets the admin password if present.
    The tenant's display name is derived from the slug: `demo`
    becomes "Demo SACCO", any other slug becomes "<Title> SACCO".
    """
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )
    from app.tenants.identity.models import User

    t = Tenant.query.filter_by(slug=slug).first()
    if t is None:
        click.echo(f"Provisioning tenant {slug!r}...")
        if slug == "demo":
            display_name = "Demo SACCO"
        elif slug == "vsla-demo":
            display_name = "Demo VSLA"
        elif edition == "group":
            display_name = f"{slug.title()} VSLA"
        elif edition == "moneylender":
            display_name = f"{slug.title()} Money Lender"
        else:
            display_name = f"{slug.title()} SACCO"
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=display_name,
            edition=edition,
            admin_email=f"admin@{slug}.ug",
            admin_password=password,
        )
        click.echo(f"  tenant {slug!r} created (id={t.id})")
    else:
        t.status = "active"
        db.session.commit()
        click.echo(f"Tenant {slug!r} exists (id={t.id}); status active")

    admin = User.query.filter_by(
        tenant_id=t.id,
        username="admin",
    ).first()
    if admin is not None:
        admin.set_password(password)
        admin.active = True
        admin.deleted_at = None
        admin.failed_logins = 0
        admin.locked_until = None
        admin.totp_secret = None
        db.session.commit()
        click.echo(f"  admin password reset to {password!r}")


def _print_group_state(t):
    """Report group-specific counters for a VSLA tenant.

    Called by `flask state` when the tenant's edition is 'group'.
    SACCO counters (GL, savings, shares, dividends, cash sessions,
    banks, journals) do not apply to a VSLA tenant by design (OQ-7):
    the cashbox is the book of record, there is no GL. This helper
    reports the group-specific metrics instead.
    """
    from sqlalchemy import func

    from app.tenants.group.models import (
        GroupAttendance,
        GroupCycle,
        GroupFineApplied,
        GroupFundTransaction,
        GroupLoan,
        GroupMeeting,
        GroupMeetingEntry,
        GroupPosition,
        GroupShareoutRun,
    )
    from app.tenants.identity.models import User
    from app.tenants.members.models import Member

    member_count = db.session.query(func.count(Member.id)).filter(Member.tenant_id == t.id).scalar()
    staff_count = db.session.query(func.count(User.id)).filter(User.tenant_id == t.id).scalar()
    cycle_count = (
        db.session.query(func.count(GroupCycle.id)).filter(GroupCycle.tenant_id == t.id).scalar()
    )
    active_cycle = db.session.query(GroupCycle).filter_by(tenant_id=t.id, status="active").first()
    position_count = (
        db.session.query(func.count(GroupPosition.id))
        .filter(GroupPosition.tenant_id == t.id)
        .scalar()
    )
    meeting_total = (
        db.session.query(func.count(GroupMeeting.id))
        .filter(GroupMeeting.tenant_id == t.id)
        .scalar()
    )
    meeting_closed = (
        db.session.query(func.count(GroupMeeting.id))
        .filter(GroupMeeting.tenant_id == t.id, GroupMeeting.status == "closed")
        .scalar()
    )
    meeting_active = (
        db.session.query(func.count(GroupMeeting.id))
        .filter(GroupMeeting.tenant_id == t.id, GroupMeeting.status == "active")
        .scalar()
    )
    attendance_count = (
        db.session.query(func.count(GroupAttendance.id))
        .filter(GroupAttendance.tenant_id == t.id)
        .scalar()
    )
    entry_count = (
        db.session.query(func.count(GroupMeetingEntry.id))
        .filter(GroupMeetingEntry.tenant_id == t.id)
        .scalar()
    )

    def _loans(status):
        return (
            db.session.query(func.count(GroupLoan.id))
            .filter(GroupLoan.tenant_id == t.id, GroupLoan.status == status)
            .scalar()
        )

    fine_waived = (
        db.session.query(func.count(GroupFineApplied.id))
        .filter(GroupFineApplied.tenant_id == t.id, GroupFineApplied.waived.is_(True))
        .scalar()
    )
    fine_settled = (
        db.session.query(func.count(GroupFineApplied.id))
        .filter(GroupFineApplied.tenant_id == t.id, GroupFineApplied.settled_at.isnot(None))
        .scalar()
    )
    fine_outstanding = (
        db.session.query(func.count(GroupFineApplied.id))
        .filter(
            GroupFineApplied.tenant_id == t.id,
            GroupFineApplied.waived.is_(False),
            GroupFineApplied.settled_at.is_(None),
        )
        .scalar()
    )

    def _fund_balance(fund_name):
        contrib = (
            db.session.query(func.coalesce(func.sum(GroupFundTransaction.amount), 0))
            .filter(
                GroupFundTransaction.tenant_id == t.id,
                GroupFundTransaction.fund == fund_name,
                GroupFundTransaction.kind.in_(("contribution", "refund")),
            )
            .scalar()
        )
        out = (
            db.session.query(func.coalesce(func.sum(GroupFundTransaction.amount), 0))
            .filter(
                GroupFundTransaction.tenant_id == t.id,
                GroupFundTransaction.fund == fund_name,
                GroupFundTransaction.kind == "disbursement",
            )
            .scalar()
        )
        return Decimal(str(contrib)) - Decimal(str(out))

    shareout_run = (
        db.session.query(GroupShareoutRun).filter(GroupShareoutRun.tenant_id == t.id).first()
    )

    click.echo("  Edition:           group (VSLA)")
    click.echo(f"  Members:           {member_count}")
    click.echo(f"  Staff users:       {staff_count}")
    if active_cycle:
        click.echo(f"  Cycles:            {cycle_count} " f"(active: #{active_cycle.cycle_number})")
    else:
        click.echo(f"  Cycles:            {cycle_count}")
    click.echo(f"  Positions:         {position_count}")
    click.echo(
        f"  Meetings:          {meeting_total} total, "
        f"{meeting_closed} closed, {meeting_active} active"
    )
    click.echo(f"  Attendance rows:   {attendance_count}")
    click.echo(f"  Meeting entries:   {entry_count}")
    click.echo(
        f"  Loans:             pending={_loans('pending')}, "
        f"active={_loans('active')}, closed={_loans('closed')}, "
        f"written_off={_loans('written_off')}"
    )
    click.echo(
        f"  Fines:             waived={fine_waived}, "
        f"settled={fine_settled}, outstanding={fine_outstanding}"
    )
    click.echo(f"  Social fund:       {_fund_balance('social'):.2f}")
    click.echo(f"  Welfare fund:      {_fund_balance('welfare'):.2f}")
    if shareout_run:
        click.echo(f"  Shareout run:      #{shareout_run.id} " f"({shareout_run.status})")
    elif active_cycle:
        click.echo("  Shareout run:      none (cycle still active)")
    else:
        click.echo("  Shareout run:      none")
    click.echo("  GL accounts:       0 (no GL by design, OQ-7)")
    click.echo("  Trial balance:     n/a (cashbox is book of record)")


# ===========================================================================
# Anomaly alerts seeder (ADR-0052 dashboard demo data)
# ===========================================================================


def _seed_anomaly_data(tenant_id, staff, members):
    """Seed demo anomaly alerts covering all rule categories and states.

    6 alerts total: 3 severities (no P1 to avoid alarming the demo),
    all 4 states (new, acknowledged, resolved, false_positive), 4
    categories (transaction, access, data, system). Uses real rule IDs
    so the dashboard renders linkable detail views.

    Also opts `admin` and `manager1` into the daily digest email.

    Idempotent: skips if any tenant-scope alert already exists.
    Platform-scope alerts (tenant_id=None) are not seeded here — the
    platform dashboard aggregates the tenant-scope alerts.
    """
    from datetime import timedelta

    from app.tenants.anomalies.models import AnomalyAlert

    if db.session.query(AnomalyAlert.id).filter_by(tenant_id=tenant_id).first() is not None:
        click.echo("  anomaly alerts: skipped (already exist)")
        return

    admin = staff.get("admin")
    manager = staff.get("manager1")
    accountant = staff.get("accountant1")

    # Opt the two anomaly.read-holding demo users in to the daily digest
    for u in (admin, manager):
        if u is not None:
            u.anomaly_digest_opted_in = True
    db.session.flush()

    if len(members) < 12:
        click.echo("  anomaly alerts: skipped (need >= 12 members for entity links)")
        return

    now = datetime.now(UTC)

    specs = [
        {
            "rule_id": "tx.structuring_threshold",
            "category": "transaction",
            "severity": "P2",
            "state": "new",
            "summary": (
                f"Structuring suspected: 3 transactions near 500,000 UGX "
                f"in 24h (member {members[5].member_no})"
            ),
            "detail": {
                "member_id": members[5].id,
                "threshold_ugx": "500000",
                "occurrence_count": 3,
            },
            "entity_type": "member",
            "entity_id": members[5].id,
            "triggered_hours_ago": 4,
            "occurrence_count": 3,
            "suspicious_activity": True,  # SAR candidate, exercise the tag+export path
        },
        {
            "rule_id": "access.login_failure_burst",
            "category": "access",
            "severity": "P2",
            "state": "new",
            "summary": "Login failure burst: 5 failures for username manager1",
            "detail": {
                "username": "manager1",
                "failed_logins": 5,
                "ip": "196.43.144.1",
            },
            "entity_type": "user",
            "entity_id": manager.id if manager else None,
            "triggered_hours_ago": 2,
        },
        {
            "rule_id": "tx.outlier_baseline",
            "category": "transaction",
            "severity": "P2",
            "state": "acknowledged",
            "summary": (f"Transaction 8.2x member baseline " f"(member {members[7].member_no})"),
            "detail": {
                "member_id": members[7].id,
                "recent_max_ugx": "820000",
                "median_ugx": "100000",
                "ratio": 8.2,
            },
            "entity_type": "member",
            "entity_id": members[7].id,
            "triggered_hours_ago": 26,
            "acknowledged_hours_ago": 20,
            "ack_by_user_id": manager.id if manager else None,
        },
        {
            "rule_id": "access.unusual_login_time",
            "category": "access",
            "severity": "P3",
            "state": "new",
            "summary": (
                "Unusual login time: user accountant1 at 02:00 UTC " "(no history in this hour)"
            ),
            "detail": {
                "user_id": accountant.id if accountant else None,
                "login_hour_utc": 2,
            },
            "entity_type": "user",
            "entity_id": accountant.id if accountant else None,
            "triggered_hours_ago": 8,
        },
        {
            "rule_id": "tx.rapid_succession",
            "category": "transaction",
            "severity": "P3",
            "state": "resolved",
            "summary": (
                f"Rapid succession: 5 transactions in 60s " f"(member {members[9].member_no})"
            ),
            "detail": {
                "member_id": members[9].id,
                "count": 5,
                "window_seconds": 60,
            },
            "entity_type": "member",
            "entity_id": members[9].id,
            "triggered_hours_ago": 48,
            "acknowledged_hours_ago": 47,
            "ack_by_user_id": manager.id if manager else None,
            "resolved_hours_ago": 45,
            "res_by_user_id": manager.id if manager else None,
            "resolution_reason": ("Confirmed as a legitimate batch import; not suspicious."),
        },
        {
            "rule_id": "tx.round_amount_burst",
            "category": "transaction",
            "severity": "P3",
            "state": "false_positive",
            "summary": (
                f"Round-amount burst: 3 round amounts today " f"(member {members[11].member_no})"
            ),
            "detail": {
                "member_id": members[11].id,
                "today_round_count": 3,
                "historical_round_ratio": 0.1,
            },
            "entity_type": "member",
            "entity_id": members[11].id,
            "triggered_hours_ago": 72,
            "acknowledged_hours_ago": 70,
            "ack_by_user_id": manager.id if manager else None,
        },
    ]

    created = 0
    for i, spec in enumerate(specs):
        triggered_at = now - timedelta(hours=spec["triggered_hours_ago"])
        ack_at = (
            now - timedelta(hours=spec["acknowledged_hours_ago"])
            if spec.get("acknowledged_hours_ago")
            else None
        )
        res_at = (
            now - timedelta(hours=spec["resolved_hours_ago"])
            if spec.get("resolved_hours_ago")
            else None
        )

        db.session.add(
            AnomalyAlert(
                tenant_id=tenant_id,
                rule_id=spec["rule_id"],
                category=spec["category"],
                severity=spec["severity"],
                state=spec["state"],
                triggered_at=triggered_at,
                first_seen_at=triggered_at,
                last_seen_at=triggered_at,
                dedupe_key=(f"demo:{spec['rule_id']}:{i}:{int(triggered_at.timestamp())}"),
                occurrence_count=spec.get("occurrence_count", 1),
                summary=spec["summary"],
                detail=spec["detail"],
                entity_type=spec.get("entity_type"),
                entity_id=spec.get("entity_id"),
                suspicious_activity=spec.get("suspicious_activity", False),
                acknowledged_by_user_id=spec.get("ack_by_user_id"),
                acknowledged_at=ack_at,
                resolved_by_user_id=spec.get("res_by_user_id"),
                resolved_at=res_at,
                resolution_reason=spec.get("resolution_reason"),
            )
        )
        created += 1

    db.session.flush()
    click.echo(
        f"  anomaly alerts: {created} "
        f"(P2=3, P3=3; states: new/acknowledged/resolved/false_positive)"
    )
    click.echo("  digest opt-in: admin, manager1")


# ===========================================================================
# Governance members seeder (ADR-0057 D2/D4, Phase 10.3a)
# ===========================================================================


def _seed_governance_members(tenant_id, staff, actor_id=None):
    """Seed a full SACCO governance roster (ADR-0057 D2, D3, D4, D5).

    Creates 7 BOARD + 3 SUPERVISORY + 3 VETTING active terms plus one
    historical RESIGNED member (removed via governance_service.remove).
    Respects D5 segregation rules by construction.
    Idempotent on governance_members table.
    """
    import datetime as dt

    from app.core.tenancy.provisioning import (
        _seed_default_governance_catalogues,
    )
    from app.tenants.governance.models import GovernanceMember
    from app.tenants.governance.services import governance_service
    from app.tenants.identity.models import Role, User

    _seed_default_governance_catalogues(tenant_id)
    db.session.flush()

    gov_role = db.session.query(Role).filter_by(name="auditor", tenant_id=None).first()
    if gov_role is None:
        click.echo("  governance: skipped (auditor role missing)")
        return

    governance_user_specs = [
        ("gov_board1", "Agnes Nakato"),
        ("gov_board2", "Robert Ssembatya"),
        ("gov_board3", "Hadijah Namutebi"),
        ("gov_super1", "Margaret Auma"),
        ("gov_super2", "Charles Okello"),
        ("gov_super3", "Sylvia Nabwire"),
        ("gov_vet1", "Joseph Kizza"),
        ("gov_vet2", "Peace Namuli"),
        ("gov_vet3", "Moses Kaggwa"),
        ("gov_former1", "Daniel Wanyama"),
    ]

    users = {}
    for username, full_name in governance_user_specs:
        u = db.session.query(User).filter_by(tenant_id=tenant_id, username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant_id,
                username=username,
                email=f"{username}@demo.local",
                full_name=full_name,
                role_id=gov_role.id,
                active=True,
            )
            u.set_password("demo-password-1")
            db.session.add(u)
        else:
            u.set_password("demo-password-1")
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
        users[username] = u
    db.session.flush()

    for key in ("admin", "manager1", "accountant1", "auditor1"):
        if staff.get(key) is not None:
            users[key] = staff[key]

    if any(
        key not in users
        for key in (
            "admin",
            "manager1",
            "accountant1",
            "auditor1",
        )
    ):
        click.echo("  governance: skipped (staff users missing)")
        return

    existing = db.session.query(GovernanceMember.id).filter_by(tenant_id=tenant_id).count()
    if existing > 0:
        click.echo(f"  governance: {existing} member(s) already exist - skipped")
        return

    today = dt.date.today()
    term_start = today - dt.timedelta(days=365)
    term_end = today + dt.timedelta(days=730)

    appointments = [
        ("BOARD", "CHAIR", "admin", "ELECTED"),
        ("BOARD", "VICE_CHAIR", "manager1", "ELECTED"),
        ("BOARD", "TREASURER", "accountant1", "ELECTED"),
        ("BOARD", "SECRETARY", "auditor1", "ELECTED"),
        ("BOARD", "MEMBER", "gov_board1", "ELECTED"),
        ("BOARD", "MEMBER", "gov_board2", "ELECTED"),
        ("BOARD", "MEMBER", "gov_board3", "ELECTED"),
        ("SUPERVISORY", "CHAIR", "gov_super1", "ELECTED"),
        ("SUPERVISORY", "SECRETARY", "gov_super2", "ELECTED"),
        ("SUPERVISORY", "MEMBER", "gov_super3", "ELECTED"),
        ("VETTING", "CHAIR", "gov_vet1", "ELECTED"),
        ("VETTING", "SECRETARY", "gov_vet2", "ELECTED"),
        ("VETTING", "MEMBER", "gov_vet3", "ELECTED"),
    ]

    for body, position, username, source in appointments:
        try:
            governance_service.appoint(
                tenant_id=tenant_id,
                body_code=body,
                position_code=position,
                person_user_id=users[username].id,
                term_start=term_start,
                term_end=term_end,
                appointment_source=source,
            )
        except governance_service.GovernanceError as exc:
            click.echo(f"    governance skip: {body}/{position}/" f"{username}: {exc}")
    db.session.flush()

    historical_ok = False
    try:
        historical = governance_service.appoint(
            tenant_id=tenant_id,
            body_code="BOARD",
            position_code="MEMBER",
            person_user_id=users["gov_former1"].id,
            term_start=today - dt.timedelta(days=545),
            term_end=today + dt.timedelta(days=550),
            appointment_source="ELECTED",
        )
        db.session.flush()
        governance_service.remove(
            member_id=historical.id,
            removed_reason="resignation",
            actor_id=actor_id,
        )
        db.session.flush()
        historical_ok = True
    except Exception as exc:
        click.echo(f"    governance historical skip: {exc}")

    db.session.commit()

    def _count(body):
        return (
            db.session.query(GovernanceMember.id)
            .filter_by(
                tenant_id=tenant_id,
                body_code=body,
                status="ACTIVE",
            )
            .count()
        )

    board = _count("BOARD")
    super_ = _count("SUPERVISORY")
    vetting = _count("VETTING")
    historical_count = (
        db.session.query(GovernanceMember.id)
        .filter(
            GovernanceMember.tenant_id == tenant_id,
            GovernanceMember.status.in_(("REMOVED", "RESIGNED", "EXPIRED")),
        )
        .count()
    )
    click.echo(
        f"  governance: BOARD={board}/7 "
        f"SUPERVISORY={super_}/3 VETTING={vetting}/3 "
        f"historical={historical_count}"
        f"{'  (resignation exercised)' if historical_ok else ''}"
    )


# ===========================================================================
# DSR seeder (ADR-0051 compliance dashboard demo data)
# ===========================================================================


def _seed_dsr_data(tenant_id, staff, members):
    """Seed one DSR export request and one real erasure.

    - Export request: recorded as a `member_dsr_requests` row with
      `request_kind=export, status=completed`. No actual export work;
      the audit trail is what matters for the compliance dashboard.
    - Erasure: calls `DsrService.erase()` on the last-seeded member so
      the demo exercises the real pseudonymisation + escrow + audit
      path. That member will appear as "Former Member" in the member
      list — the exact post-DSR state.

    Idempotent: skips if any DSR request already exists for the tenant.
    """
    from datetime import timedelta

    from app.tenants.members.models import MemberDsrRequest
    from app.tenants.members.services.dsr_service import DsrService

    if db.session.query(MemberDsrRequest.id).filter_by(tenant_id=tenant_id).first() is not None:
        click.echo("  DSR: skipped (already exist)")
        return

    admin = staff.get("admin")
    if admin is None:
        click.echo("  DSR: skipped (no admin user)")
        return
    if len(members) < 3:
        click.echo("  DSR: skipped (need >= 3 members)")
        return

    now = datetime.now(UTC)

    # --- Export request (completed, no erasure) ---
    export_member = members[-2]
    db.session.add(
        MemberDsrRequest(
            tenant_id=tenant_id,
            member_id=export_member.id,
            request_kind="export",
            status="completed",
            requested_at=now - timedelta(days=3),
            requested_by_user_id=admin.id,
            reason=("Member exercised DPA 2019 access right; " "export delivered by staff."),
            completed_at=now - timedelta(days=3),
        )
    )
    db.session.flush()
    click.echo(f"  DSR: export request for member {export_member.member_no}")

    # --- Erasure via the real service (creates escrow + request) ---
    erase_member = members[-1]
    try:
        DsrService.erase(
            member_id=erase_member.id,
            actor_user_id=admin.id,
            reason=(
                "Member exercised DPA 2019 erasure right; PII "
                "pseudonymised with escrow retention (S.I. 51/2020 "
                "Reg 33(1))."
            ),
        )
        click.echo(
            f"  DSR: erased member {erase_member.member_no} " f"(escrow row + audit trail created)"
        )
    except Exception as exc:
        db.session.rollback()
        click.echo(f"  DSR: erasure skipped: {exc}")
