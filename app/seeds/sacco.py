"""Seeding commands + helpers extracted from app/cli.py per debt [92c].

Functions preserved verbatim; inline imports corrected for package move.
"""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import click

from ..extensions import db
from ._common import (
    _seed_anomaly_data,
    _seed_cash_and_bank_lifecycle,
    _seed_dsr_data,
    _seed_governance_members,
    _seed_loan_lifecycle,
)
from .preflight import ensure_db_at_head

DEFAULT_DEMO_MEMBERS = 50


def seed_demo_sacco(tenant, members, reset, seed, history_days=0):
    """Populate a demo tenant with realistic SACCO data.

    Creates branches, staff users, members, savings accounts with
    three months of deposits, share accounts with one purchase
    each, a dividend declaration covering every share account,
    one open cash session, two bank accounts, the four default
    loan products, and five loan applications spanning the
    Part 2 state machine (draft, submitted, withdrawn).

    Every money movement posts a balanced journal entry through
    ``GLService.post()``. The trial balance and the member-to-
    account consistency are asserted at the end.

    Safe to re-run.
    """
    ensure_db_at_head()
    from sqlalchemy import func as _sqlfunc, text as sa_text

    from ..core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
        set_tenant,
    )
    from ..platform.tenants.models import Tenant

    rng = random.Random(seed)

    t = Tenant.query.filter_by(slug=tenant).first()
    if t is None:
        click.echo(
            f"Tenant {tenant!r} not found. Run 'flask demo-reset' "
            f"or 'flask seed-demo-tenant' first.",
            err=True,
        )
        raise SystemExit(1)

    click.echo(f"Seeding tenant {t.slug!r} (id={t.id})...")

    set_platform_admin(True)
    db.session.execute(sa_text("SET LOCAL app.is_platform_admin = 'true'"))
    set_tenant(t)
    db.session.execute(sa_text(f"SET LOCAL app.current_tenant = {int(t.id)}"))

    if reset:
        _reset_tenant_operational_data(t.id)
        click.echo("  existing operational data wiped")

    _seed_products(t.id)
    db.session.flush()

    branches = _ensure_branches(t.id)
    click.echo(f"  branches: {len(branches)}")

    staff = _ensure_staff_users(t.id)
    click.echo(f"  staff users: {len([k for k in staff if staff[k]])}")

    from ..tenants.members.models import Member

    existing_members = db.session.query(Member.id).filter_by(tenant_id=t.id).count()
    if existing_members < members:
        if existing_members > 0:
            # Top-up: reseed to avoid NIN collisions with members created
            # under the same --seed in a prior run. Fresh seed (existing=0)
            # is unchanged -- rng stays as created at line 74.
            # Debt [92-followup-seed-idempotency].
            rng = random.Random(seed + existing_members)
        _create_members(
            t.id,
            members - existing_members,
            branches,
            rng,
        )
    all_members = db.session.query(Member).filter_by(tenant_id=t.id).all()
    click.echo(f"  members: {len(all_members)}")

    savings_counts = _seed_savings(t.id, staff, rng)
    if history_days > 0:
        hist_counts = _seed_savings_daily_history(
            t.id,
            staff,
            branches,
            rng,
            history_days,
        )
        click.echo(
            f"  savings: {savings_counts['accounts']} accounts, "
            f"{savings_counts['transactions']}+{hist_counts['transactions']} txns, "
            f"{hist_counts['sessions']} cash sessions"
        )
    else:
        click.echo(
            f"  savings: {savings_counts['accounts']} accounts, "
            f"{savings_counts['transactions']} transactions"
        )

    share_counts = _seed_shares(t.id, rng)
    click.echo(
        f"  shares: {share_counts['accounts']} accounts, "
        f"{share_counts['transactions']} transactions"
    )

    div = _seed_dividend(t.id, staff)
    if div is not None:
        click.echo(f"  dividend: {div.total_amount} UGX across " f"{len(div.allocations)} accounts")

    session = _seed_cash_session(t.id, staff, branches)
    if session is not None:
        click.echo("  cash: 1 open session")

    bank_counts = _seed_bank_accounts(t.id)
    if bank_counts:
        click.echo(f"  bank accounts: {bank_counts}")

    # Phase 4 Part 2 — loan applications and guarantors.
    # Runs last so it can reference the members, savings, and
    # loan products seeded above. Uses the application_service
    # and guarantor_service, so any service bug surfaces here
    # during seeding (before a user clicks the UI).
    _seed_loan_applications(t.id, staff, rng)
    _seed_loan_lifecycle(t.id, staff)
    _seed_cash_and_bank_lifecycle(t.id, staff, session)
    _seed_anomaly_data(t.id, staff, all_members)
    # Governance runs BEFORE DSR: DsrService.erase() dispatches
    # the anomaly engine on a committed session, and subsequent
    # SQL would raise InvalidRequestError. Order matters here.
    _seed_governance_members(t.id, staff)
    _seed_dsr_data(t.id, staff, all_members)

    db.session.commit()
    clear_platform_admin()

    # -- Verify -----------------------------------------------------
    from ..tenants.accounting.models import (
        BankAccount,
        JournalEntry,
        JournalLine,
    )
    from ..tenants.loans.models import (
        LoanApplication,
        LoanGuarantor,
        LoanProduct,
    )
    from ..tenants.savings.models import SavingsAccount
    from ..tenants.shares.models import ShareAccount

    member_count = db.session.query(Member.id).filter_by(tenant_id=t.id).count()
    savings_count = db.session.query(SavingsAccount.id).filter_by(tenant_id=t.id).count()
    share_count = db.session.query(ShareAccount.id).filter_by(tenant_id=t.id).count()
    bank_count = db.session.query(BankAccount.id).filter_by(tenant_id=t.id).count()
    entries = db.session.query(JournalEntry.id).filter_by(tenant_id=t.id).count()
    loan_product_count = db.session.query(LoanProduct.id).filter_by(tenant_id=t.id).count()
    loan_app_count = db.session.query(LoanApplication.id).filter_by(tenant_id=t.id).count()
    loan_guarantor_count = db.session.query(LoanGuarantor.id).filter_by(tenant_id=t.id).count()
    from ..tenants.anomalies.models import AnomalyAlert as _AnomalyAlert
    from ..tenants.members.models import (
        MemberDsrRequest as _MemberDsrRequest,
        MemberPiiEscrow as _MemberPiiEscrow,
    )

    anomaly_count = db.session.query(_AnomalyAlert.id).filter_by(tenant_id=t.id).count()
    dsr_count = db.session.query(_MemberDsrRequest.id).filter_by(tenant_id=t.id).count()
    escrow_count = db.session.query(_MemberPiiEscrow.id).filter_by(tenant_id=t.id).count()
    dr = (
        db.session.query(
            _sqlfunc.coalesce(
                _sqlfunc.sum(JournalLine.debit),
                0,
            )
        )
        .filter(JournalLine.tenant_id == t.id)
        .scalar()
    )
    cr = (
        db.session.query(
            _sqlfunc.coalesce(
                _sqlfunc.sum(JournalLine.credit),
                0,
            )
        )
        .filter(JournalLine.tenant_id == t.id)
        .scalar()
    )

    click.echo("")
    click.echo("Verification:")
    click.echo(f"  members:           {member_count}")
    click.echo(f"  savings accounts:  {savings_count}")
    click.echo(f"  share accounts:    {share_count}")
    click.echo(f"  bank accounts:     {bank_count}")
    click.echo(f"  journal entries:   {entries}")
    click.echo(f"  loan products:     {loan_product_count}")
    click.echo(f"  loan applications: {loan_app_count}")
    click.echo(f"  loan guarantors:   {loan_guarantor_count}")
    click.echo(f"  anomaly alerts:    {anomaly_count}")
    click.echo(f"  DSR requests:      {dsr_count}")
    click.echo(f"  PII escrow rows:   {escrow_count}")
    click.echo(f"  total debits:      {dr}")
    click.echo(f"  total credits:     {cr}")

    # Governance roster verification (Phase 10.3a)
    from ..tenants.governance.models import (
        GovernanceMember as _GovMember,
    )

    def _gov_count(body):
        return (
            db.session.query(_GovMember.id)
            .filter_by(
                tenant_id=t.id,
                body_code=body,
                status="ACTIVE",
            )
            .count()
        )

    gov_board = _gov_count("BOARD")
    gov_super = _gov_count("SUPERVISORY")
    gov_vetting = _gov_count("VETTING")
    click.echo(f"  governance BOARD:  {gov_board}")
    click.echo(f"  governance SUPER:  {gov_super}")
    click.echo(f"  governance VETTING:{gov_vetting}")

    failed = False

    if member_count < members:
        click.echo(
            f"  MEMBER COUNT BELOW TARGET: {member_count} < {members}",
            err=True,
        )
        failed = True
    if savings_count != member_count:
        click.echo(
            f"  SAVINGS MISMATCH: {savings_count} accounts " f"for {member_count} members",
            err=True,
        )
        failed = True
    if share_count != member_count:
        click.echo(
            f"  SHARES MISMATCH: {share_count} accounts " f"for {member_count} members",
            err=True,
        )
        failed = True
    if dr != cr:
        click.echo("  TRIAL BALANCE DOES NOT BALANCE", err=True)
        failed = True
    if gov_board < 5 or gov_super < 3 or gov_vetting < 3:
        click.echo("  GOVERNANCE ROSTER INCOMPLETE", err=True)
        failed = True

    if failed:
        raise SystemExit(2)

    click.echo("  consistency OK")
    click.echo("  trial balance balances")
    click.echo("")
    click.echo(f"Login: http://127.0.0.1:8000/auth/login?__tenant={t.slug}")


# -----------------------------------------------------------------


# -----------------------------------------------------------------
# seed-demo-sacco helpers
# -----------------------------------------------------------------


def _reset_tenant_operational_data(tenant_id):
    """Wipe a tenant's operational data in FK-safe order.

    Every ALTER and DELETE is wrapped in a SAVEPOINT so one bad table
    name or FK conflict does not poison the whole transaction.
    Uses a raw DBAPI connection; users, branches, GL accounts, and
    products are preserved.
    """
    conn = db.engine.raw_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute(f"SET app.current_tenant = {int(tenant_id)}")
            cur.execute("SET app.is_platform_admin = 'true'")

            _rls_tables = [
                "loan_guarantors",
                "loan_provisions",
                "loan_transactions",
                "loan_schedule",
                "loans",
                "loan_applications",
                "bank_statement_lines",
                "bank_statement_imports",
                "bank_reconciliations",
                "bank_accounts",
                "dividend_allocations",
                "dividend_declarations",
                "cash_movements",
                "cash_sessions",
                "share_transactions",
                "share_accounts",
                "savings_transactions",
                "savings_accounts",
                "journal_adjustments",
                "accounting_periods",
                "journal_lines",
                "journal_entries",
                "group_shareout_payouts",
                "group_shareout_runs",
                "group_fund_transactions",
                "group_loan_repayments",
                "group_loans",
                "group_fine_applied",
                "group_fines_catalog",
                "group_meeting_entries",
                "group_attendance",
                "group_meetings",
                "group_positions",
                "group_cycles",
                "member_documents",
                "beneficiaries",
                "next_of_kin",
                "members",
                "member_dsr_requests",
                "member_pii_escrow",
                "anomaly_alert_events",
                "anomaly_alerts",
                "governance_members",
                "position_catalogue",
                "body_catalogue",
            ]

            for tbl in _rls_tables:
                cur.execute("SAVEPOINT rls_disable")
                try:
                    cur.execute(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY')
                    cur.execute("RELEASE SAVEPOINT rls_disable")
                except Exception:
                    cur.execute("ROLLBACK TO SAVEPOINT rls_disable")

            deletes = [
                "DELETE FROM loan_guarantors WHERE tenant_id = %s",
                "DELETE FROM loan_provisions WHERE tenant_id = %s",
                "DELETE FROM loan_transactions WHERE tenant_id = %s",
                "DELETE FROM loan_schedule WHERE tenant_id = %s",
                "DELETE FROM loans WHERE tenant_id = %s",
                "DELETE FROM loan_applications WHERE tenant_id = %s",
                "DELETE FROM bank_statement_lines WHERE tenant_id = %s",
                "DELETE FROM bank_statement_imports WHERE tenant_id = %s",
                "DELETE FROM bank_reconciliations WHERE tenant_id = %s",
                "DELETE FROM bank_accounts WHERE tenant_id = %s",
                "DELETE FROM dividend_allocations WHERE tenant_id = %s",
                "DELETE FROM dividend_declarations WHERE tenant_id = %s",
                "DELETE FROM cash_movements WHERE tenant_id = %s",
                "DELETE FROM cash_sessions WHERE tenant_id = %s",
                "DELETE FROM share_transactions WHERE tenant_id = %s",
                "DELETE FROM share_accounts WHERE tenant_id = %s",
                "DELETE FROM savings_transactions WHERE tenant_id = %s",
                "DELETE FROM savings_accounts WHERE tenant_id = %s",
                "DELETE FROM journal_adjustments WHERE tenant_id = %s",
                "DELETE FROM accounting_periods WHERE tenant_id = %s",
                "DELETE FROM journal_lines WHERE tenant_id = %s",
                "DELETE FROM journal_entries WHERE tenant_id = %s",
                "DELETE FROM group_shareout_payouts WHERE tenant_id = %s",
                "DELETE FROM group_shareout_runs WHERE tenant_id = %s",
                "DELETE FROM group_fund_transactions WHERE tenant_id = %s",
                "DELETE FROM group_loan_repayments WHERE tenant_id = %s",
                "DELETE FROM group_loans WHERE tenant_id = %s",
                "DELETE FROM group_fine_applied WHERE tenant_id = %s",
                "DELETE FROM group_fines_catalog WHERE tenant_id = %s",
                "DELETE FROM group_meeting_entries WHERE tenant_id = %s",
                "DELETE FROM group_attendance WHERE tenant_id = %s",
                "DELETE FROM group_meetings WHERE tenant_id = %s",
                "DELETE FROM group_positions WHERE tenant_id = %s",
                "DELETE FROM group_cycles WHERE tenant_id = %s",
                "DELETE FROM anomaly_alert_events WHERE tenant_id = %s",
                "DELETE FROM anomaly_alerts WHERE tenant_id = %s",
                "DELETE FROM member_documents WHERE tenant_id = %s",
                "DELETE FROM beneficiaries WHERE tenant_id = %s",
                "DELETE FROM next_of_kin WHERE tenant_id = %s",
                "DELETE FROM member_dsr_requests WHERE tenant_id = %s",
                "DELETE FROM member_pii_escrow WHERE tenant_id = %s",
                "DELETE FROM members WHERE tenant_id = %s",
                # Phase 10.3a - governance tables
                "DELETE FROM governance_members WHERE tenant_id = %s",
                "DELETE FROM position_catalogue WHERE tenant_id = %s",
                "DELETE FROM body_catalogue WHERE tenant_id = %s",
            ]

            for stmt in deletes:
                cur.execute("SAVEPOINT delete_one")
                try:
                    cur.execute(stmt, (tenant_id,))
                    cur.execute("RELEASE SAVEPOINT delete_one")
                except Exception:
                    cur.execute("ROLLBACK TO SAVEPOINT delete_one")

            for tbl in _rls_tables:
                cur.execute("SAVEPOINT rls_enable")
                try:
                    cur.execute(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY')
                    cur.execute(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY')
                    cur.execute("RELEASE SAVEPOINT rls_enable")
                except Exception:
                    cur.execute("ROLLBACK TO SAVEPOINT rls_enable")

            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
    finally:
        conn.close()


def _seed_products(tenant_id):
    """Seed default savings, shares, and loan products if not present.

    The primary path imports the three seeders from
    ``app.core.tenancy.provisioning``. Loan products were added in
    Phase 4 Part 1; the import sits in the same try block so an
    environment that predates the loan seeder still seeds savings
    and shares via the primary path — it just does not get a loan
    catalogue until the code is updated.

    The fallback path (ImportError) creates a single savings and a
    single share product manually. That path is for a broken or
    partial install where the provisioning module does not import;
    it does not create loan products. If the primary path succeeds,
    the fallback is never reached.
    """
    try:
        from ..core.tenancy.provisioning import (
            _seed_default_loan_products,
            _seed_default_savings_products,
            _seed_default_shares_products,
        )

        _seed_default_savings_products(tenant_id)
        _seed_default_shares_products(tenant_id)
        _seed_default_loan_products(tenant_id)
        return
    except ImportError:
        pass

    from ..tenants.savings.models import (
        SavingsProduct,
        SavingsProductRate,
    )
    from ..tenants.shares.models import ShareProduct

    if (
        db.session.query(SavingsProduct.id)
        .filter_by(
            tenant_id=tenant_id,
        )
        .count()
        == 0
    ):
        sp = SavingsProduct(
            tenant_id=tenant_id,
            code="ORDINARY",
            name="Ordinary Savings",
            interest_method="average_daily_balance",
            interest_rate=Decimal("3.00"),
            minimum_balance=Decimal("0.00"),
            monthly_fee=Decimal("0.00"),
            active=True,
        )
        db.session.add(sp)
        db.session.flush()
        db.session.add(
            SavingsProductRate(
                tenant_id=tenant_id,
                product_id=sp.id,
                effective_from=date.today(),
                annual_rate=Decimal("3.00"),
            )
        )

    if (
        db.session.query(ShareProduct.id)
        .filter_by(
            tenant_id=tenant_id,
        )
        .count()
        == 0
    ):
        db.session.add(
            ShareProduct(
                tenant_id=tenant_id,
                code="ORD",
                name="Ordinary Shares",
                par_value=Decimal("10000.00"),
                minimum_shares=5,
                active=True,
            )
        )


def _ensure_branches(tenant_id):
    from ..tenants.organization.models import Branch

    specs = [
        ("MAIN", "Main Branch"),
        ("KLA", "Kampala Road Branch"),
        ("ENT", "Entebbe Road Branch"),
    ]
    out = []
    for code, name in specs:
        b = (
            db.session.query(Branch)
            .filter_by(
                tenant_id=tenant_id,
                code=code,
            )
            .first()
        )
        if b is None:
            b = Branch(
                tenant_id=tenant_id,
                code=code,
                name=name,
                active=True,
            )
            db.session.add(b)
            db.session.flush()
        out.append(b)
    return out


def _ensure_staff_users(tenant_id):
    from ..tenants.identity.models import Role, User

    specs = [
        ("manager1", "manager"),
        ("teller1", "teller"),
        ("accountant1", "accountant"),
        ("auditor1", "auditor"),
    ]
    out = {}
    for username, role_name in specs:
        u = (
            db.session.query(User)
            .filter_by(
                tenant_id=tenant_id,
                username=username,
            )
            .first()
        )
        if u is None:
            role = (
                db.session.query(Role)
                .filter_by(
                    name=role_name,
                    tenant_id=None,
                )
                .first()
            )
            if role is None:
                continue
            u = User(
                tenant_id=tenant_id,
                username=username,
                email=f"{username}@demo.local",
                full_name=username.replace("1", "").title(),
                role_id=role.id,
                active=True,
            )
            db.session.add(u)
        u.set_password("demo-password-1")
        u.active = True
        u.deleted_at = None
        u.failed_logins = 0
        u.locked_until = None
        u.totp_secret = None
        out[username] = u

    admin = (
        db.session.query(User)
        .filter_by(
            tenant_id=tenant_id,
            username="admin",
        )
        .first()
    )
    out["admin"] = admin
    db.session.flush()
    return out


def _create_members(tenant_id, count, branches, rng):
    from ..tenants.members.models import Member
    from ..tenants.members.services.member_number_service import (
        MemberNumberService,
    )
    from ..tenants.members.services.member_service import (
        _blind_index,
        _encrypt_value,
        _normalize_phone,
    )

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
        "Hadijah",
        "Robert",
        "Agnes",
        "Paul",
        "Sylvia",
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

    today = date.today()
    for _ in range(count):
        first = rng.choice(GIVEN)
        last = rng.choice(LAST)
        months_ago = rng.randint(1, 6)
        joined = today - timedelta(days=months_ago * 30 + rng.randint(0, 29))

        try:
            member_no = MemberNumberService.next(tenant_id)
        except Exception:
            return

        m = Member(
            tenant_id=tenant_id,
            member_no=member_no,
            first_name=first,
            last_name=last,
            gender=rng.choice(["male", "female"]),
            date_of_birth=date(
                rng.randint(1965, 2000),
                rng.randint(1, 12),
                rng.randint(1, 28),
            ),
            branch_id=rng.choice(branches).id,
            status="active",
            joined_at=datetime.combine(
                joined,
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        phone = f"+2567{rng.randint(10000000, 99999999)}"
        phone_norm = _normalize_phone(phone)
        m.phone_enc = _encrypt_value(phone_norm, tenant_id)
        m.phone_hash = _blind_index(phone_norm, tenant_id)
        if rng.random() < 0.85:
            nin = f"CM{rng.randint(1000000000, 9999999999)}AB"
            m.nin_enc = _encrypt_value(nin, tenant_id)
            m.nin_hash = _blind_index(nin, tenant_id)
        db.session.add(m)
        db.session.flush()


def _seed_savings(tenant_id, staff, rng):
    from ..tenants.accounting.services.gl_service import GLService
    from ..tenants.members.models import Member
    from ..tenants.savings.models import (
        SavingsAccount,
        SavingsProduct,
        SavingsTransaction,
    )

    ordinary = (
        db.session.query(SavingsProduct)
        .filter_by(
            tenant_id=tenant_id,
            code="ORDINARY",
        )
        .first()
    )
    if ordinary is None:
        return {"accounts": 0, "transactions": 0}

    teller = staff.get("teller1") or staff.get("admin")
    actor_id = teller.id if teller else None
    members = (
        db.session.query(Member)
        .filter_by(
            tenant_id=tenant_id,
        )
        .all()
    )

    accounts_count = 0
    txn_count = 0
    today = date.today()

    for m in members:
        if (
            db.session.query(SavingsAccount.id)
            .filter_by(
                tenant_id=tenant_id,
                member_id=m.id,
            )
            .first()
            is not None
        ):
            continue

        joined = m.joined_at.date() if m.joined_at else today
        months = min(3, max(1, (today - joined).days // 30))

        acct = SavingsAccount(
            tenant_id=tenant_id,
            member_id=m.id,
            product_id=ordinary.id,
            account_no=f"SAV-{m.id:06d}",
            balance=Decimal("0.00"),
            interest_accrued_unposted=Decimal("0.00"),
            last_accrual_date=joined,
            status="active",
            opened_at=datetime.combine(
                joined,
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        db.session.add(acct)
        db.session.flush()
        accounts_count += 1

        balance = Decimal("0")
        for k in range(months):
            posted = joined + timedelta(days=30 * k)
            if posted > today:
                break
            amount = Decimal(str(rng.choice([20000, 50000, 100000, 150000, 200000])))
            balance += amount

            txn = SavingsTransaction(
                tenant_id=tenant_id,
                account_id=acct.id,
                kind="deposit",
                amount=amount,
                balance_after=balance,
                posted_at=datetime.combine(
                    posted,
                    datetime.min.time(),
                    tzinfo=UTC,
                ),
                posted_by_user_id=actor_id,
            )
            db.session.add(txn)
            db.session.flush()
            txn_count += 1

            GLService.post(
                source_kind="savings.deposit",
                source_id=txn.id,
                posting_date=posted,
                lines=[
                    {"code": "1000", "debit": amount},
                    {"code": "2000", "credit": amount},
                ],
                tenant_id=tenant_id,
            )

        acct.balance = balance

    db.session.flush()
    return {"accounts": accounts_count, "transactions": txn_count}


def _seed_savings_daily_history(tenant_id, staff, branches, rng, days):
    """Seed N business days of daily savings + cash activity.

    For each Mon-Fri day in [today-days, today-1]:
      - Open teller cash session at 08:00 UTC (backdated)
      - 2-5 deposits on random member accounts (5k-50k, backdated)
      - 0-1 withdrawal (only if balance allows, backdated)
      - Cash movements (record_in/record_out) for each txn
      - Close session at 17:00 UTC with matching expected (0 variance)

    Every active member gets one ORDINARY savings account opened at
    the window start (balance 0). Uses Phase A backdate-ready services
    so business rows and GL entries agree on dates.

    Distinct from _seed_savings (single-shot snapshot); this produces
    realistic day-over-day activity for the "3 months of history" demo.
    """
    from datetime import time as dt_time

    from ..tenants.cash.services import movement_service, session_service
    from ..tenants.members.models import Member
    from ..tenants.savings.models import SavingsAccount, SavingsProduct
    from ..tenants.savings.services import transaction_service

    ordinary = (
        db.session.query(SavingsProduct).filter_by(tenant_id=tenant_id, code="ORDINARY").first()
    )
    if ordinary is None:
        return {"accounts": 0, "transactions": 0, "sessions": 0}

    teller = staff.get("teller1") or staff.get("admin")
    if teller is None:
        return {"accounts": 0, "transactions": 0, "sessions": 0}
    actor_id = teller.id

    # Idempotency (s60 fix): skip if history already seeded. Prior
    # history loop leaves N closed sessions for this teller; fresh tenants
    # have none. Without this guard, re-runs hit ADR-0027 D6 'one open
    # session per teller' on day-1 because _seed_cash_session leaves a
    # 'today live' open session after the loop completes.
    from datetime import UTC as _hUTC, datetime as _hdt, timedelta as _htd

    from ..tenants.cash.models import CashSession as _HCashSession

    _h_cutoff = _hdt.combine(
        date.today() - _htd(days=1),
        _hdt.min.time(),
        tzinfo=_hUTC,
    )
    _h_existing = (
        db.session.query(_HCashSession.id)
        .filter(
            _HCashSession.tenant_id == tenant_id,
            _HCashSession.teller_id == teller.id,
            _HCashSession.status == "closed",
            _HCashSession.opened_at < _h_cutoff,
        )
        .count()
    )
    if _h_existing > 0:
        click.echo(f"  savings-history: skipped ({_h_existing} historical sessions exist)")
        return {"accounts": 0, "transactions": 0, "sessions": 0}

    branch_id = getattr(teller, "branch_id", None) or (branches[0].id if branches else None)
    if branch_id is None:
        return {"accounts": 0, "transactions": 0, "sessions": 0}

    members = db.session.query(Member).filter_by(tenant_id=tenant_id, status="active").all()
    if not members:
        return {"accounts": 0, "transactions": 0, "sessions": 0}

    today = date.today()
    window_start = today - timedelta(days=days)

    accounts = []
    new_acct_count = 0
    for m in members:
        existing = (
            db.session.query(SavingsAccount).filter_by(tenant_id=tenant_id, member_id=m.id).first()
        )
        if existing is not None:
            accounts.append(existing)
            continue
        acct = SavingsAccount(
            tenant_id=tenant_id,
            member_id=m.id,
            product_id=ordinary.id,
            account_no=f"SAV-{m.id:06d}",
            balance=Decimal("0.00"),
            interest_accrued_unposted=Decimal("0.00"),
            last_accrual_date=window_start,
            status="active",
            opened_at=datetime.combine(window_start, datetime.min.time(), tzinfo=UTC),
        )
        db.session.add(acct)
        db.session.flush()
        accounts.append(acct)
        new_acct_count += 1

    deposit_amounts = [5000, 10000, 15000, 20000, 30000, 50000]
    txn_count = 0
    sessions_count = 0
    opening = Decimal("500000.00")

    for offset in range(days):
        d = window_start + timedelta(days=offset)
        if d.weekday() >= 5:
            continue

        open_when = datetime.combine(d, dt_time(8, 0), tzinfo=UTC)
        sess = session_service.open_session(
            teller_id=teller.id,
            branch_id=branch_id,
            opening_amount=opening,
            opened_at=open_when,
        )
        db.session.flush()

        day_in = Decimal("0")
        day_out = Decimal("0")
        for _ in range(rng.randint(2, 5)):
            acct = rng.choice(accounts)
            amount = Decimal(str(rng.choice(deposit_amounts)))
            when = datetime.combine(
                d,
                dt_time(rng.randint(9, 15), rng.randint(0, 59)),
                tzinfo=UTC,
            )
            txn = transaction_service.deposit(
                account_id=acct.id,
                amount=amount,
                actor_id=actor_id,
                posted_at=when,
            )
            db.session.flush()
            movement_service.record_in(
                session_id=sess.id,
                amount=amount,
                actor_id=actor_id,
                source_kind="savings.deposit",
                source_id=txn.id,
                posted_at=when,
            )
            db.session.flush()
            day_in += amount
            txn_count += 1

        if rng.random() < 0.4:
            acct = rng.choice(accounts)
            db.session.refresh(acct)
            if acct.balance >= Decimal("20000"):
                amount = Decimal(str(rng.choice([5000, 10000, 15000])))
                if acct.balance - amount >= Decimal("0"):
                    when = datetime.combine(
                        d,
                        dt_time(rng.randint(9, 15), rng.randint(0, 59)),
                        tzinfo=UTC,
                    )
                    txn = transaction_service.withdraw(
                        account_id=acct.id,
                        amount=amount,
                        actor_id=actor_id,
                        posted_at=when,
                    )
                    db.session.flush()
                    movement_service.record_out(
                        session_id=sess.id,
                        amount=amount,
                        actor_id=actor_id,
                        source_kind="savings.withdrawal",
                        source_id=txn.id,
                        posted_at=when,
                    )
                    db.session.flush()
                    day_out += amount
                    txn_count += 1

        close_when = datetime.combine(d, dt_time(17, 0), tzinfo=UTC)
        expected = opening + day_in - day_out
        session_service.close_session(
            session_id=sess.id,
            closing_amount=expected,
            closed_at=close_when,
            actor_id=actor_id,
        )
        db.session.flush()
        sessions_count += 1

    db.session.flush()
    return {
        "accounts": new_acct_count,
        "transactions": txn_count,
        "sessions": sessions_count,
    }


def _seed_shares(tenant_id, rng):
    from ..tenants.accounting.services.gl_service import GLService
    from ..tenants.members.models import Member
    from ..tenants.shares.models import (
        ShareAccount,
        ShareProduct,
        ShareTransaction,
    )

    product = (
        db.session.query(ShareProduct)
        .filter_by(
            tenant_id=tenant_id,
        )
        .order_by(ShareProduct.id.asc())
        .first()
    )
    if product is None:
        return {"accounts": 0, "transactions": 0}

    members = (
        db.session.query(Member)
        .filter_by(
            tenant_id=tenant_id,
        )
        .all()
    )
    today = date.today()

    accounts_count = 0
    txn_count = 0
    for m in members:
        if (
            db.session.query(ShareAccount.id)
            .filter_by(
                tenant_id=tenant_id,
                member_id=m.id,
            )
            .first()
            is not None
        ):
            continue

        shares = rng.choice([5, 10, 15, 20, 25, 50])
        joined = m.joined_at.date() if m.joined_at else today

        acct = ShareAccount(
            tenant_id=tenant_id,
            member_id=m.id,
            product_id=product.id,
            shares_held=shares,
            opened_at=datetime.combine(
                joined,
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        db.session.add(acct)
        db.session.flush()
        accounts_count += 1

        amount = (Decimal(product.par_value) * shares).quantize(Decimal("0.01"))
        txn = ShareTransaction(
            tenant_id=tenant_id,
            account_id=acct.id,
            kind="purchase",
            shares=shares,
            amount=amount,
            posted_at=datetime.combine(
                joined,
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        db.session.add(txn)
        db.session.flush()
        txn_count += 1

        GLService.post(
            source_kind="shares.purchase",
            source_id=txn.id,
            posting_date=joined,
            lines=[
                {"code": "1000", "debit": amount},
                {"code": "2010", "credit": amount},
            ],
            tenant_id=tenant_id,
        )

    db.session.flush()
    return {"accounts": accounts_count, "transactions": txn_count}


def _seed_dividend(tenant_id, staff):
    from ..tenants.shares.models import DividendDeclaration
    from ..tenants.shares.services.dividend_service import (
        declare_and_allocate,
    )

    admin = staff.get("admin")
    if admin is None:
        return None

    today = date.today()
    declared_on = today - timedelta(days=15)

    existing = (
        db.session.query(DividendDeclaration.id)
        .filter_by(
            tenant_id=tenant_id,
            declared_on=declared_on,
        )
        .first()
    )
    if existing is not None:
        return None

    try:
        return declare_and_allocate(
            total_amount=Decimal("150000.00"),
            declared_on=declared_on,
            ex_date=today - timedelta(days=7),
            declared_by_user_id=admin.id,
            notes="FY2025 interim dividend",
        )
    except Exception as exc:
        click.echo(f"  dividend skipped: {exc}")
        return None


def _seed_cash_session(tenant_id, staff, branches):
    from ..tenants.cash.models import CashSession

    teller = staff.get("teller1")
    if teller is None:
        return None

    existing = (
        db.session.query(CashSession)
        .filter_by(
            tenant_id=tenant_id,
            status="open",
        )
        .first()
    )
    if existing is not None:
        return existing

    tbl = CashSession.__table__

    teller_col = None
    for c in tbl.columns:
        if c.foreign_keys and any(fk.target_fullname == "users.id" for fk in c.foreign_keys):
            teller_col = c.name
            break
    if teller_col is None:
        click.echo("  cash session skipped: no column has a FK to users.id")
        return None

    branch_col = None
    for c in tbl.columns:
        if c.foreign_keys and any(fk.target_fullname == "branches.id" for fk in c.foreign_keys):
            branch_col = c.name
            break

    kwargs = {"tenant_id": tenant_id, teller_col: teller.id}

    if branch_col is not None:
        teller_branch_id = getattr(teller, "branch_id", None)
        if teller_branch_id:
            kwargs[branch_col] = teller_branch_id
        elif branches:
            kwargs[branch_col] = branches[0].id
        else:
            click.echo("  cash session skipped: no branch available")
            return None

    now = datetime.now(UTC)
    for col in tbl.columns:
        if col.name in kwargs or col.primary_key:
            continue
        if col.nullable or col.server_default is not None:
            continue
        if col.default is not None:
            continue
        if col.foreign_keys:
            continue

        t = col.type
        tname = type(t).__name__
        name = col.name

        if name in ("status", "state"):
            kwargs[name] = "open"
        elif name in ("business_date", "session_date", "opened_on"):
            kwargs[name] = now.date()
        elif name in ("opening_amount", "opening_balance"):
            kwargs[name] = Decimal("500000.00")
        elif "String" in tname or "VARCHAR" in tname.upper():
            length = getattr(t, "length", None) or 8
            kwargs[name] = "X" * min(length, 8)
        elif "Integer" in tname:
            kwargs[name] = 0
        elif "Numeric" in tname or "Decimal" in tname:
            kwargs[name] = Decimal("0")
        elif "Boolean" in tname:
            kwargs[name] = False
        elif "DateTime" in tname:
            kwargs[name] = now
        elif "Date" in tname:
            kwargs[name] = now.date()
        elif "LargeBinary" in tname:
            kwargs[name] = b""

    session = CashSession(**kwargs)
    db.session.add(session)
    db.session.flush()
    return session


def _seed_bank_accounts(tenant_id):
    """Seed two demo bank accounts.

    Both accounts point at GL code `1010 Bank - Main` because the
    default chart has only one bank-balance code. The per-account
    `current_balance` cache is therefore imprecise in the demo;
    Phase 5 gives each bank account its own GL code.

    `1050 Bank - In Transit` is deliberately not used here. It is
    the reconciling account for cheques in transit (ADR-0039 D4),
    not a bank-balance account.

    Idempotent: skips an account whose `(bank_name,
    account_number)` already exists.
    """
    from ..tenants.accounting.models import BankAccount, GLAccount

    gl_by_code = {
        g.code: g
        for g in db.session.query(GLAccount)
        .filter_by(
            tenant_id=tenant_id,
        )
        .all()
    }

    specs = [
        {
            "bank_name": "Stanbic Bank",
            "branch_name": "Kampala Road",
            "account_name": "Demo SACCO - Current",
            "account_number": "0100001234567",
            "account_type": "current",
            "gl_code": "1010",
            "opening_balance": Decimal("0.00"),
        },
        {
            "bank_name": "Centenary Bank",
            "branch_name": "Entebbe Road",
            "account_name": "Demo SACCO - Savings",
            "account_number": "3100009876543",
            "account_type": "savings",
            "gl_code": "1011",
            "opening_balance": Decimal("0.00"),
        },
    ]

    created = 0
    for spec in specs:
        existing = (
            db.session.query(BankAccount.id)
            .filter_by(
                tenant_id=tenant_id,
                bank_name=spec["bank_name"],
                account_number=spec["account_number"],
            )
            .first()
        )
        if existing is not None:
            continue

        # ADR-0045 D8 / R1.14 - refuse codes reserved for
        # non-bank purposes (Cash on Hand, Bank-In-Transit, Loan
        # Loss Allowance, Loans Receivable, Interest Receivable).
        if spec["gl_code"] in ("1000", "1050", "1090", "1100", "1110"):
            click.echo(
                f"  bank account skipped: GL code {spec['gl_code']!r} " f"is reserved (ADR-0045 D8)"
            )
            continue

        # ADR-0045 D4 / R1.14 - create the GL account on demand if
        # the demo's code is not in the tenant's chart yet (e.g.
        # 1011 for Centenary, which DEFAULT_GL_ACCOUNTS omits).
        gl = gl_by_code.get(spec["gl_code"])
        if gl is None:
            gl = GLAccount(
                tenant_id=tenant_id,
                code=spec["gl_code"],
                name=f"Bank - {spec['bank_name']}",
                type="asset",
            )
            db.session.add(gl)
            db.session.flush()
            gl_by_code[spec["gl_code"]] = gl

        db.session.add(
            BankAccount(
                tenant_id=tenant_id,
                bank_name=spec["bank_name"],
                branch_name=spec["branch_name"],
                account_name=spec["account_name"],
                account_number=spec["account_number"],
                account_type=spec["account_type"],
                currency="UGX",
                gl_account_id=gl.id,
                opening_balance=spec["opening_balance"],
                opening_balance_date=date.today(),
                current_balance=spec["opening_balance"],
                current_balance_date=date.today(),
                active=True,
            )
        )
        created += 1

    db.session.flush()
    return created


def _seed_loan_applications(tenant_id, staff, rng):
    """Seed five loan applications spanning the Part 2 state machine.

    Uses `application_service` and `guarantor_service`, not direct
    model creation. That choice is deliberate:

      - The seed doubles as an end-to-end integration smoke test.
        If a service bug breaks the workflow, `demo-reset` fails
        loudly and the bug is caught before a user clicks the UI.
      - The data is guaranteed to pass all business rules: savings
        multiple, product bounds, guarantor requirements. A demo
        that shows an application that could not have been filed
        honestly would be misleading.

    The five applications demonstrate:

      1. Empty draft (EMERG, 0 guarantors required) — ready to
         submit with one click.
      2. Draft with proposed guarantors (BUSINESS, 2 required) —
         the "waiting for consent" state; cannot submit until
         both accept.
      3. Submitted small (EMERG) — the happy path through submit;
         Part 3 will add the Approve button.
      4. Submitted large with accepted guarantors (BUSINESS) —
         the full workflow including consent; ready for Part 3's
         review → approve path.
      5. Withdrawn (EMERG, withdrawn 5 days ago) — the reversible
         state; "Return to draft" button is live.

    Deliberately NOT seeded: `under_review`, `approved`,
    `rejected`, `disbursed`. The Part 2 service machine cannot
    produce them. Part 3 extends this seed once those transitions
    land.

    Idempotent at the tenant level: skips silently if any
    application exists. Use `flask demo-reset` to reset the whole
    demo (this function's caller passes `reset=True` which wipes
    first).

    Skips gracefully (with a warning) if prerequisites are missing:
    not enough products, not enough members, not enough members
    with sufficient savings. The demo remains usable; it just has
    fewer applications.
    """
    from sqlalchemy import func as _sqlfunc

    from ..tenants.loans.models import LoanApplication, LoanProduct
    from ..tenants.loans.services import (
        application_service,
        guarantor_service,
    )
    from ..tenants.members.models import Member
    from ..tenants.savings.models import SavingsAccount

    # Idempotency — skip if applications already exist for this tenant.
    existing = db.session.query(LoanApplication.id).filter_by(tenant_id=tenant_id).first()
    if existing is not None:
        click.echo("  loan applications: skipped (already exist)")
        return

    # Load the two products used by the seed.
    products = {
        p.code: p for p in db.session.query(LoanProduct).filter_by(tenant_id=tenant_id).all()
    }
    if "EMERG" not in products or "BUSINESS" not in products:
        click.echo("  loan applications: skipped (EMERG/BUSINESS products not found)")
        return

    admin = staff.get("admin")
    if admin is None:
        click.echo("  loan applications: skipped (no admin user)")
        return
    actor_id = admin.id

    # Sort members by total savings descending. This guarantees
    # that applicants have enough savings to satisfy the product's
    # max_savings_multiple check, and that guarantors have enough
    # to cover their pledges.
    savings_rows = dict(
        db.session.query(
            SavingsAccount.member_id,
            _sqlfunc.coalesce(_sqlfunc.sum(SavingsAccount.balance), 0),
        )
        .filter(
            SavingsAccount.tenant_id == tenant_id,
            SavingsAccount.status == "active",
        )
        .group_by(SavingsAccount.member_id)
        .all()
    )
    candidates = [
        (m, savings_rows.get(m.id, Decimal("0")))
        for m in db.session.query(Member).filter_by(tenant_id=tenant_id, status="active").all()
    ]
    # Pledges are 100k, requests are 100k-400k. Filter to members
    # whose savings are at least 200k so every role they play
    # (applicant or guarantor) is safe.
    candidates = [(m, s) for (m, s) in candidates if s >= Decimal("200000")]
    candidates.sort(key=lambda pair: pair[1], reverse=True)

    if len(candidates) < 5:
        click.echo(
            f"  loan applications: skipped "
            f"(need 5 members with savings >= 200000; have {len(candidates)})"
        )
        return

    # Small helpers — each catches its service exception so a
    # single failure does not abort the whole seed. The demo
    # will have fewer applications but still be usable.
    def _safe_create(label, **kwargs):
        try:
            return application_service.create(**kwargs)
        except Exception as exc:
            click.echo(f"    loan application '{label}' skipped: {exc}")
            return None

    def _safe_add_guarantor(application, member_id, pledge):
        try:
            return guarantor_service.add(
                application,
                member_id=member_id,
                pledged_amount=pledge,
                actor_id=actor_id,
            )
        except Exception as exc:
            click.echo(f"    guarantor skipped: {exc}")
            return None

    def _safe_accept(guarantor):
        try:
            guarantor_service.accept(guarantor, actor_id=actor_id)
        except Exception as exc:
            click.echo(f"    guarantor accept skipped: {exc}")

    def _safe_submit(application):
        try:
            application_service.submit(application, actor_id=actor_id)
            return True
        except Exception as exc:
            click.echo(f"    submit skipped for application #{application.id}: {exc}")
            return False

    created = 0

    # -- Application 1: empty draft, EMERG, no guarantors -------
    app_1 = _safe_create(
        "draft-empty",
        member_id=candidates[0][0].id,
        product_id=products["EMERG"].id,
        requested_amount=Decimal("100000.00"),
        requested_term_months=3,
        purpose="Emergency medical expense for a family member",
    )
    if app_1 is not None:
        created += 1

    # -- Application 2: draft with proposed guarantors ---------
    app_2 = _safe_create(
        "draft-with-guarantors",
        member_id=candidates[1][0].id,
        product_id=products["BUSINESS"].id,
        requested_amount=Decimal("300000.00"),
        requested_term_months=6,
        purpose="Restocking inventory for a small shop",
    )
    if app_2 is not None:
        created += 1
        _safe_add_guarantor(app_2, candidates[2][0].id, Decimal("100000.00"))
        _safe_add_guarantor(app_2, candidates[3][0].id, Decimal("100000.00"))

    # -- Application 3: submitted small loan (EMERG) -----------
    app_3 = _safe_create(
        "submitted-small",
        member_id=candidates[2][0].id,
        product_id=products["EMERG"].id,
        requested_amount=Decimal("150000.00"),
        requested_term_months=4,
        purpose="School fees for the upcoming term",
    )
    if app_3 is not None:
        created += 1
        _safe_submit(app_3)

    # -- Application 4: submitted large with accepted guarantors
    app_4 = _safe_create(
        "submitted-large",
        member_id=candidates[3][0].id,
        product_id=products["BUSINESS"].id,
        requested_amount=Decimal("400000.00"),
        requested_term_months=12,
        purpose="Working capital for a growing agricultural venture",
    )
    if app_4 is not None:
        created += 1
        g_c = _safe_add_guarantor(app_4, candidates[4][0].id, Decimal("100000.00"))
        if g_c is not None:
            _safe_accept(g_c)
        g_d = _safe_add_guarantor(app_4, candidates[0][0].id, Decimal("100000.00"))
        if g_d is not None:
            _safe_accept(g_d)
        _safe_submit(app_4)

    # -- Application 5: withdrawn (within 30-day window) -------
    app_5 = _safe_create(
        "withdrawn",
        member_id=candidates[4][0].id,
        product_id=products["EMERG"].id,
        requested_amount=Decimal("200000.00"),
        requested_term_months=6,
        purpose="Business purchase, later cancelled",
    )
    if app_5 is not None:
        created += 1
        if _safe_submit(app_5):
            try:
                application_service.withdraw(app_5, actor_id=actor_id)
            except Exception as exc:
                click.echo(f"    withdraw skipped for application #{app_5.id}: {exc}")

    # -- Summary --------------------------------------------------
    db.session.commit()

    if created == 0:
        click.echo("  loan applications: 0 (all skipped)")
        return

    status_counts = dict(
        db.session.query(
            LoanApplication.status,
            _sqlfunc.count(LoanApplication.id),
        )
        .filter_by(tenant_id=tenant_id)
        .group_by(LoanApplication.status)
        .all()
    )
    summary = ", ".join(f"{count} {status}" for status, count in sorted(status_counts.items()))
    click.echo(f"  loan applications: {created} ({summary})")

    from ..tenants.loans.models import LoanGuarantor

    guarantor_count = db.session.query(LoanGuarantor.id).filter_by(tenant_id=tenant_id).count()
    if guarantor_count > 0:
        g_status_counts = dict(
            db.session.query(
                LoanGuarantor.status,
                _sqlfunc.count(LoanGuarantor.id),
            )
            .filter_by(tenant_id=tenant_id)
            .group_by(LoanGuarantor.status)
            .all()
        )
        g_summary = ", ".join(
            f"{count} {status}" for status, count in sorted(g_status_counts.items())
        )
        click.echo(f"  loan guarantors:   {guarantor_count} ({g_summary})")
