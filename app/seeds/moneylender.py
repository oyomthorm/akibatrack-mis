"""Seeding/CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim. Import header is a superset of the pre-split
cli.py header (per-module trims are a follow-up cleanup).
"""

import click

from ..extensions import db
from ._common import (
    _seed_anomaly_data,
    _seed_cash_and_bank_lifecycle,
    _seed_dsr_data,
)
from .preflight import ensure_db_at_head

# ===== seed-demo-moneylender (internal; called by demo-seed-editions) =====


def seed_demo_moneylender(tenant, members, seed, history_days=0):
    """Populate a moneylender-edition demo tenant.

    Moneylender has no savings, no shares, no dividends (ADR-0053
    D2). It has: customers, 3 ML loan products, loans at all
    reachable statuses, collateral, anomaly alerts (inherited per
    ADR-0052), DSR (inherited per D13), balanced journal entries.

    Data produced:
      - 20 customers (85% active, 15% pending_kyc demo mix)
      - 4 staff: admin, manager1, loan_officer1, teller1
      - 8 loan applications:
          2 draft, 1 submitted, 1 under_review, 1 withdrawn,
          4 disbursed -> 4 loans
      - 4 loans:
          active (30% repaid)
          in_arrears (status set directly)
          closed (fully repaid)
          written_off (status set directly)
      - 3 collateral: vehicle (active), land_title (in_arrears),
        household_goods (written_off)
      - Anomaly alerts (inherited from _seed_anomaly_data)
      - DSR export + erase (inherited from _seed_dsr_data)

    DOCUMENTED GAPS (not produced by this seeder):
      - Cash session + bank accounts: moneylender cash workflow
        not yet differentiated from SACCO; deferred to a follow-up
        session if a distinguishing workflow emerges.
      - "rejected" application state: reject() service signature
        not confirmed; skipped rather than direct-set a status that
        would misrepresent service-verified state.
      - Multi-branch: D16 defers; single branch only.
      - Moneylender governance: D16 defers; no governance rows.
    """
    ensure_db_at_head()
    import random as _random
    from datetime import UTC as _UTC, date as _date, datetime as _datetime, timedelta as _td
    from decimal import Decimal as _Dec

    from sqlalchemy import func as _func2, text as _text2

    from ..core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
        set_tenant,
    )
    from ..platform.tenants.models import Tenant
    from ..tenants.accounting.models import JournalLine
    from ..tenants.identity.models import Role, User
    from ..tenants.loans.models import (
        Loan,
        LoanApplication,
        LoanCollateral,
        LoanProduct,
    )
    from ..tenants.loans.services import (
        application_service,
        collateral_service as _cs,
        loan_service,
        repayment_service,
    )
    from ..tenants.members.models import Member
    from ..tenants.members.services.member_service import MemberService
    from ..tenants.organization.models import Branch

    rng = _random.Random(seed)

    # --- Guard: tenant + edition ---
    t = Tenant.query.filter_by(slug=tenant).first()
    if t is None:
        click.echo(
            f"Tenant {tenant!r} not found. Run 'flask demo-seed-editions' "
            f"or provision it via ProvisioningService first.",
            err=True,
        )
        raise SystemExit(1)
    if getattr(t, "edition", None) != "moneylender":
        click.echo(
            f"Tenant {tenant!r} edition={getattr(t, 'edition', '?')}, " f"not moneylender.",
            err=True,
        )
        raise SystemExit(1)

    click.echo(f"Seeding moneylender tenant {t.slug!r} (id={t.id})...")

    set_platform_admin(True)
    db.session.execute(_text2("SET LOCAL app.is_platform_admin = 'true'"))
    set_tenant(t)
    db.session.execute(_text2(f"SET LOCAL app.current_tenant = {int(t.id)}"))

    # --- Branches (multi-branch money lender, s59) ---
    _BRANCHES = [
        ("HQ", "Kampala HQ"),
        ("GULU", "Gulu Branch"),
        ("MBARARA", "Mbarara Branch"),
    ]
    branches_by_code = {}
    for _bc, _bname in _BRANCHES:
        _b = Branch.query.filter_by(tenant_id=t.id, code=_bc).first()
        if _b is None:
            _b = Branch(tenant_id=t.id, code=_bc, name=_bname, active=True)
            db.session.add(_b)
            db.session.flush()
        branches_by_code[_bc] = _b
    branch = branches_by_code["HQ"]
    branches_list = [branches_by_code[c] for c, _ in _BRANCHES]

    # --- Staff users ---
    staff = {}
    for username, role_name, full_name in (
        ("admin", "tenant_admin", "Administrator"),
        ("manager1", "manager", "Manager"),
        ("loan_officer1", "loan_officer", "Loan Officer"),
        ("teller1", "teller", "Teller"),
    ):
        role = Role.query.filter_by(
            name=role_name,
            tenant_id=None,
        ).first()
        if role is None:
            click.echo(f"  WARN: role {role_name!r} missing", err=True)
            continue
        u = User.query.filter_by(
            tenant_id=t.id,
            username=username,
        ).first()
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
        staff[role_name] = u
    db.session.flush()
    admin_user = staff.get("tenant_admin")
    manager_user = staff.get("manager")
    if admin_user is None:
        click.echo("  ERROR: no tenant_admin user", err=True)
        raise SystemExit(1)
    click.echo(f"  staff: {', '.join(k for k in staff if staff[k])}")

    # Alias teller -> teller1 early so cash-session and history blocks find it
    _early_teller = staff.get("teller")
    if _early_teller is not None:
        staff["teller1"] = _early_teller

    # --- Bank account so the bank lifecycle block can import (s95) ---
    try:
        _seed_moneylender_bank_account(t.id)
    except Exception as exc:
        click.echo(f"  bank account skipped: {exc}")
    # --- Cash session + movements (fixes [88-seed-moneylender-cash], s55) ---
    # The Cash nav link is visible for moneylender (ADR-0053 D5), so the
    # demo must have at least one open cash session with movements. Bank
    # statement import is a separate gap ([88-seed-moneylender-bank]).
    from ..tenants.cash.models import CashSession as _CashSession
    from ..tenants.cash.services import session_service as _cash_svc

    _existing_cash = _CashSession.query.filter_by(tenant_id=t.id).count()
    if history_days == 0 and _existing_cash == 0:
        _teller1 = staff.get("teller1")
        if _teller1 is not None:
            try:
                _cash_sess = _cash_svc.open_session(
                    teller_id=_teller1.id,
                    branch_id=branch.id,
                    opening_amount=_Dec("100000.00"),
                )
                db.session.flush()
                _seed_cash_and_bank_lifecycle(t.id, staff, _cash_sess)
                db.session.flush()
                click.echo(f"  cash session: opened (id={_cash_sess.id})")
            except Exception as exc:
                click.echo(f"  cash session skipped: {exc}")
        else:
            click.echo("  cash session: skipped (no teller1)")
    else:
        click.echo(
            f"  cash session: skipped ({_existing_cash} exist)"
        )  # Helpers _seed_anomaly_data and _seed_dsr_data expect keys
    # "admin" and "manager1" (mirrors the sacco seeder's
    # _ensure_staff_users contract). Add aliases so both helpers
    # find their actors; without these, DSR skips as "no admin"
    # and anomaly digest opt-in silently no-ops.
    staff["admin"] = admin_user
    if manager_user is not None:
        staff["manager1"] = manager_user
    _teller1 = staff.get("teller")
    if _teller1 is not None:
        staff["teller1"] = _teller1

    # --- Customers ---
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
    existing_count = Member.query.filter_by(tenant_id=t.id).count()
    to_create = max(0, members - existing_count)
    for i in range(to_create):
        idx = existing_count + i
        try:
            MemberService.create(
                tenant_id=t.id,
                actor_id=admin_user.id,
                data={
                    "first_name": GIVEN[idx % len(GIVEN)],
                    "last_name": LAST[idx % len(LAST)],
                    "phone": f"+2567{rng.randint(10000000, 99999999)}",
                    "date_of_birth": _date(
                        1970 + (idx % 30),
                        1 + (idx % 12),
                        1 + (idx % 28),
                    ),
                    "gender": "female" if idx % 2 == 0 else "male",
                    "branch_id": branches_list[idx % len(branches_list)].id,
                },
            )
        except Exception as exc:
            click.echo(f"    customer skipped: {exc}")

    # Promote most drafts to active; leave some as pending_kyc for demo
    draft_members = Member.query.filter_by(
        tenant_id=t.id,
        status="draft",
    ).all()
    for i, m in enumerate(draft_members):
        m.status = "pending_kyc" if i % 7 == 6 else "active"
    db.session.flush()

    all_members = Member.query.filter_by(tenant_id=t.id, status="active").order_by(Member.id).all()
    pending_kyc_count = Member.query.filter_by(
        tenant_id=t.id,
        status="pending_kyc",
    ).count()
    click.echo(f"  customers: {len(all_members)} active, " f"{pending_kyc_count} pending_kyc")
    if len(all_members) < 8:
        click.echo(
            "  ERROR: need >= 8 active customers to seed all loan " "states",
            err=True,
        )
        raise SystemExit(1)

    # --- Loan products ---
    products = {p.code: p for p in LoanProduct.query.filter_by(tenant_id=t.id).all()}
    expected_codes = {"ML_SHORT", "ML_MEDIUM", "ML_SALARY"}
    missing = expected_codes - set(products.keys())
    if missing:
        click.echo(
            f"  WARN: expected ML products missing: {missing}",
            err=True,
        )
    if not products:
        click.echo(
            "  ERROR: no loan products found; provisioning did not " "seed ML products",
            err=True,
        )
        raise SystemExit(1)
    click.echo(f"  loan products: {', '.join(sorted(products.keys()))}")

    short_p = products.get("ML_SHORT") or next(iter(products.values()))
    medium_p = products.get("ML_MEDIUM") or short_p

    # --- Loan applications ---
    existing_apps = LoanApplication.query.filter_by(tenant_id=t.id).count()
    created_apps = 0
    created_loans = 0
    created_collateral = 0
    today = _date.today()

    if existing_apps == 0:

        def _mk_app(member, product, amount, term, purpose):
            try:
                app = application_service.create(
                    member_id=member.id,
                    product_id=product.id,
                    requested_amount=_Dec(amount),
                    requested_term_months=term,
                    purpose=purpose,
                )
                db.session.flush()
                return app
            except Exception as exc:
                click.echo(f"    app create skipped: {exc}")
                return None

        def _mk_loan(app, disbursed_days_ago):
            try:
                application_service.submit(app, actor_id=admin_user.id)
                db.session.flush()
                application_service.approve(app, actor=manager_user)
                db.session.flush()
                loan = loan_service.create_from_application(
                    app,
                    actor_id=manager_user.id,
                )
                db.session.flush()
                disb_date = today - _td(days=disbursed_days_ago)
                first_due = disb_date + _td(days=30)
                loan_service.disburse(
                    loan,
                    disbursement_date=disb_date,
                    first_due_date=first_due,
                    actor_id=manager_user.id,
                )
                db.session.flush()
                return loan
            except Exception as exc:
                click.echo(f"    app->loan skipped: {exc}")
                return None

        # 2 drafts
        for i in range(2):
            if (
                _mk_app(
                    all_members[i],
                    short_p,
                    "50000.00",
                    3,
                    "Emergency medical expense",
                )
                is not None
            ):
                created_apps += 1

        # 1 submitted
        app_sub = _mk_app(
            all_members[2],
            medium_p,
            "150000.00",
            6,
            "Restocking small shop",
        )
        if app_sub is not None:
            try:
                application_service.submit(app_sub, actor_id=admin_user.id)
                db.session.flush()
                created_apps += 1
            except Exception as exc:
                click.echo(f"    submit skipped: {exc}")

        # 1 under_review
        app_rev = _mk_app(
            all_members[3],
            medium_p,
            "200000.00",
            9,
            "Farming inputs for the season",
        )
        if app_rev is not None:
            try:
                application_service.submit(app_rev, actor_id=admin_user.id)
                db.session.flush()
                application_service.review(app_rev, actor_id=manager_user.id)
                db.session.flush()
                created_apps += 1
            except Exception as exc:
                click.echo(f"    review skipped: {exc}")

        # 1 withdrawn
        app_wd = _mk_app(
            all_members[4],
            short_p,
            "40000.00",
            3,
            "Business purchase, later cancelled",
        )
        if app_wd is not None:
            try:
                application_service.submit(app_wd, actor_id=admin_user.id)
                db.session.flush()
                application_service.withdraw(app_wd, actor_id=admin_user.id)
                db.session.flush()
                created_apps += 1
            except Exception as exc:
                click.echo(f"    withdraw skipped: {exc}")

        # Active loan
        app_active = _mk_app(
            all_members[5],
            short_p,
            "80000.00",
            3,
            "School fees for children",
        )
        if app_active is not None:
            created_apps += 1
            loan_active = _mk_loan(app_active, disbursed_days_ago=30)
            if loan_active is not None:
                created_loans += 1
                try:
                    partial = (loan_active.balance_principal * _Dec("0.30")).quantize(_Dec("0.01"))
                    repayment_service.post(
                        loan_active,
                        amount=partial,
                        posting_date=today,
                        actor_id=manager_user.id,
                    )
                    db.session.flush()
                except Exception as exc:
                    click.echo(f"    repayment skipped: {exc}")
                try:
                    _cs.create_for_loan(
                        loan_active,
                        kind="vehicle",
                        description="Motorcycle used for deliveries",
                        owner_name=(f"{all_members[5].first_name} " f"{all_members[5].last_name}"),
                    )
                    db.session.flush()
                    created_collateral += 1
                except Exception as exc:
                    click.echo(f"    collateral skipped: {exc}")

        # In-arrears loan
        app_arr = _mk_app(
            all_members[6],
            medium_p,
            "250000.00",
            6,
            "Small business expansion",
        )
        if app_arr is not None:
            created_apps += 1
            loan_arr = _mk_loan(app_arr, disbursed_days_ago=90)
            if loan_arr is not None:
                created_loans += 1
                try:
                    loan_arr.status = "in_arrears"
                    db.session.flush()
                except Exception as exc:
                    click.echo(f"    in_arrears status skipped: {exc}")
                try:
                    _cs.create_for_loan(
                        loan_arr,
                        kind="title_deed",
                        description="Kibanja land title",
                        owner_name=(f"{all_members[6].first_name} " f"{all_members[6].last_name}"),
                    )
                    db.session.flush()
                    created_collateral += 1
                except Exception as exc:
                    click.echo(f"    collateral skipped: {exc}")

        # Closed loan
        app_closed = _mk_app(
            all_members[7],
            short_p,
            "60000.00",
            2,
            "Household emergency",
        )
        if app_closed is not None:
            created_apps += 1
            loan_closed = _mk_loan(app_closed, disbursed_days_ago=90)
            if loan_closed is not None:
                created_loans += 1
                try:
                    repayment_service.post(
                        loan_closed,
                        amount=loan_closed.balance_principal,
                        posting_date=today - _td(days=30),
                        actor_id=manager_user.id,
                    )
                    db.session.flush()
                except Exception as exc:
                    click.echo(f"    full repay skipped: {exc}")

        # Written-off loan
        wo_member = all_members[8] if len(all_members) > 8 else all_members[0]
        app_wo = _mk_app(
            wo_member,
            short_p,
            "70000.00",
            3,
            "Defaulted loan",
        )
        if app_wo is not None:
            created_apps += 1
            loan_wo = _mk_loan(app_wo, disbursed_days_ago=180)
            if loan_wo is not None:
                created_loans += 1
                try:
                    loan_wo.status = "written_off"
                    loan_wo.written_off_at = _datetime.now(_UTC)
                    db.session.flush()
                except Exception as exc:
                    click.echo(f"    write_off status skipped: {exc}")
                try:
                    _cs.create_for_loan(
                        loan_wo,
                        kind="other",
                        description="Household items pledged",
                        owner_name=(f"{wo_member.first_name} " f"{wo_member.last_name}"),
                    )
                    db.session.flush()
                    created_collateral += 1
                except Exception as exc:
                    click.echo(f"    collateral skipped: {exc}")

        db.session.commit()
        click.echo(
            f"  applications: {created_apps} "
            f"(2 draft, 1 submitted, 1 under_review, 1 withdrawn, "
            f"4 disbursed)"
        )
        click.echo(f"  loans: {created_loans} " f"(active, in_arrears, closed, written_off)")
        click.echo(f"  collateral: {created_collateral}")
    else:
        click.echo(f"  loan applications: skipped ({existing_apps} already exist)")

    # --- History mode (s59) ---
    if history_days > 0:
        hist = _seed_moneylender_history(
            t.id,
            staff,
            branches_list,
            all_members,
            rng,
            history_days,
        )
        click.echo(
            f"  history: {hist['loans']} loans, "
            f"{hist['repayments']} repayments, "
            f"{hist['sessions']} cash sessions"
        )

    # --- Anomaly alerts (inherited per ADR-0052) ---
    try:
        _seed_anomaly_data(t.id, staff, all_members)
    except Exception as exc:
        click.echo(f"  anomaly alerts skipped: {exc}")

    # --- DSR (inherited per D13) ---
    try:
        _seed_dsr_data(t.id, staff, all_members)
    except Exception as exc:
        click.echo(f"  DSR skipped: {exc}")

    # --- Verify ---
    db.session.commit()
    clear_platform_admin()

    total_members = Member.query.filter_by(tenant_id=t.id).count()
    member_total = Member.query.filter_by(
        tenant_id=t.id,
        status="active",
    ).count()
    app_total = LoanApplication.query.filter_by(tenant_id=t.id).count()
    loan_total = Loan.query.filter_by(tenant_id=t.id).count()
    coll_total = LoanCollateral.query.filter_by(tenant_id=t.id).count()
    dr = (
        db.session.query(_func2.coalesce(_func2.sum(JournalLine.debit), 0))
        .filter(JournalLine.tenant_id == t.id)
        .scalar()
    )
    cr = (
        db.session.query(_func2.coalesce(_func2.sum(JournalLine.credit), 0))
        .filter(JournalLine.tenant_id == t.id)
        .scalar()
    )

    click.echo("")
    click.echo("Moneylender verification:")
    click.echo(f"  customers:         {total_members} " f"(active={member_total})")
    click.echo(f"  loan products:     {len(products)}")
    click.echo(f"  applications:      {app_total}")
    click.echo(f"  loans:             {loan_total}")
    click.echo(f"  collateral:        {coll_total}")
    click.echo(f"  total debits:      {dr}")
    click.echo(f"  total credits:     {cr}")

    failed = False
    if total_members < members:
        click.echo(
            f"  CUSTOMER COUNT BELOW TARGET: {total_members} < {members} "
            f"(active={member_total})",
            err=True,
        )
        failed = True
    if dr != cr:
        click.echo("  TRIAL BALANCE DOES NOT BALANCE", err=True)
        failed = True
    if failed:
        raise SystemExit(2)

    click.echo("  consistency OK")
    click.echo("  trial balance balances")
    click.echo("")
    click.echo(f"Login: http://127.0.0.1:8000/auth/login?__tenant={t.slug}")
    click.echo("  admin / demo-password-1")
    click.echo("  manager1 / demo-password-1 (approvals)")
    click.echo("  loan_officer1 / demo-password-1")
    click.echo("  teller1 / demo-password-1")


def _seed_moneylender_bank_account(tenant_id):
    """Seed one demo bank account so the reconciliation UI has data.

    Closes [88-seed-moneylender-bank]. Idempotent: skips if any
    active BankAccount exists for the tenant. Points at the default
    1010 GL account seeded by provisioning.
    """
    from decimal import Decimal

    from ..tenants.accounting.models import BankAccount, GLAccount

    existing = db.session.query(BankAccount.id).filter_by(tenant_id=tenant_id, active=True).first()
    if existing is not None:
        return

    gl1010 = db.session.query(GLAccount).filter_by(tenant_id=tenant_id, code="1010").first()
    if gl1010 is None:
        click.echo("  bank account skipped: 1010 GL missing")
        return

    acct = BankAccount(
        tenant_id=tenant_id,
        bank_name="Stanbic Bank",
        branch_name="Kampala Road",
        account_name="Demo Moneylender - Current",
        account_number="0100009999999",
        account_type="current",
        currency="UGX",
        gl_account_id=gl1010.id,
        opening_balance=Decimal("0.00"),
        current_balance=Decimal("0.00"),
        active=True,
    )
    db.session.add(acct)
    db.session.flush()
    click.echo(f"  bank account: created (id={acct.id}, gl=1010)")


def _seed_moneylender_history(tenant_id, staff, branches_list, all_members, rng, days):
    """Seed N business days of moneylender loan + cash history (s59).

    MAIN branch runs daily cash sessions (open 0, close 0, variance 0 --
    moneylender loan ops post to GL, not teller drawer). New loan every
    7-10 business days: create -> submit -> approve -> disburse with
    backdated disbursement_date. Occasional repayments spread over the
    window via backdated posting_date. Uses service layer end-to-end.
    """
    from datetime import UTC as _UTC, date as _date, datetime as _datetime, timedelta as _td
    from decimal import Decimal as _Dec

    from ..tenants.cash.services import session_service as _sess_svc
    from ..tenants.loans.models import LoanProduct as _LP
    from ..tenants.loans.services import (
        application_service as _app_svc,
        loan_service as _loan_svc,
        repayment_service as _repay_svc,
    )

    admin_user = staff.get("tenant_admin")
    manager_user = staff.get("manager")
    teller = staff.get("teller1")
    if admin_user is None or manager_user is None or teller is None:
        return {"loans": 0, "repayments": 0, "sessions": 0}

    # Idempotency (s60 fix): skip if history already seeded. See s60 log.
    from ..tenants.cash.models import CashSession as _MCashSession

    _m_cutoff = _datetime.combine(
        _date.today() - _td(days=1),
        _datetime.min.time(),
        tzinfo=_UTC,
    )
    _m_existing = (
        db.session.query(_MCashSession.id)
        .filter(
            _MCashSession.tenant_id == tenant_id,
            _MCashSession.teller_id == teller.id,
            _MCashSession.status == "closed",
            _MCashSession.opened_at < _m_cutoff,
        )
        .count()
    )
    if _m_existing > 0:
        click.echo(f"  history: skipped ({_m_existing} historical sessions exist)")
        return {"loans": 0, "repayments": 0, "sessions": 0}

    main_branch = branches_list[0]
    products = {p.code: p for p in db.session.query(_LP).filter_by(tenant_id=tenant_id).all()}
    short_p = products.get("ML_SHORT") or (next(iter(products.values())) if products else None)
    if short_p is None:
        return {"loans": 0, "repayments": 0, "sessions": 0}

    today = _date.today()
    window_start = today - _td(days=days)

    loans_count = 0
    repay_count = 0
    sessions_count = 0
    next_loan_offset = rng.randint(1, 3)
    active_loans = []

    for offset in range(days):
        d = window_start + _td(days=offset)
        if d.weekday() >= 5:
            continue

        open_when = _datetime.combine(d, _datetime.min.time(), tzinfo=_UTC).replace(hour=8)
        try:
            sess = _sess_svc.open_session(
                teller_id=teller.id,
                branch_id=main_branch.id,
                opening_amount=_Dec("0.00"),
                opened_at=open_when,
            )
            db.session.flush()
        except Exception as exc:
            click.echo(f"    history session skipped: {exc}")
            continue

        if offset >= next_loan_offset:
            cust = rng.choice(all_members)
            try:
                app = _app_svc.create(
                    member_id=cust.id,
                    product_id=short_p.id,
                    requested_amount=_Dec(str(rng.choice([50000, 80000, 100000, 150000]))),
                    requested_term_months=rng.choice([1, 2, 3]),
                    purpose="Working capital",
                )
                db.session.flush()
                _app_svc.submit(app, actor_id=admin_user.id)
                db.session.flush()
                _app_svc.approve(app, actor=manager_user)
                db.session.flush()
                loan = _loan_svc.create_from_application(app, actor_id=manager_user.id)
                db.session.flush()
                disb_date = d + _td(days=rng.randint(0, 2))
                first_due = disb_date + _td(days=30)
                _loan_svc.disburse(
                    loan,
                    disbursement_date=disb_date,
                    first_due_date=first_due,
                    actor_id=manager_user.id,
                )
                db.session.flush()
                active_loans.append(loan)
                loans_count += 1
            except Exception as exc:
                click.echo(f"    history loan skipped: {exc}")
            next_loan_offset = offset + rng.randint(7, 10)

        if active_loans and rng.random() < 0.15:
            target = rng.choice(active_loans)
            try:
                db.session.refresh(target)
                if target.status in ("active", "in_arrears") and target.balance_principal > _Dec(
                    "0.00"
                ):
                    amt = (target.balance_principal * _Dec(str(rng.uniform(0.1, 0.4)))).quantize(
                        _Dec("0.01")
                    )
                    if amt > _Dec("0.00"):
                        _repay_svc.post(
                            target,
                            amount=amt,
                            posting_date=d,
                            actor_id=manager_user.id,
                        )
                        db.session.flush()
                        repay_count += 1
            except Exception as exc:
                click.echo(f"    history repayment skipped: {exc}")

        close_when = _datetime.combine(d, _datetime.min.time(), tzinfo=_UTC).replace(hour=17)
        try:
            _sess_svc.close_session(
                session_id=sess.id,
                closing_amount=_Dec("0.00"),
                closed_at=close_when,
                actor_id=teller.id,
            )
            db.session.flush()
            sessions_count += 1
        except Exception as exc:
            click.echo(f"    history close skipped: {exc}")

    # Leave today's session open so demo looks live
    try:
        today_open = _datetime.combine(today, _datetime.min.time(), tzinfo=_UTC).replace(hour=8)
        _sess_svc.open_session(
            teller_id=teller.id,
            branch_id=main_branch.id,
            opening_amount=_Dec("100000.00"),
            opened_at=today_open,
        )
        db.session.flush()
    except Exception as exc:
        click.echo(f"    final open session skipped: {exc}")

    db.session.flush()
    return {
        "loans": loans_count,
        "repayments": repay_count,
        "sessions": sessions_count,
    }
