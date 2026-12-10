"""Smoke tests for the composed UI — one per write route.

Each test POSTs a valid form, follows the redirect, and asserts the
resource is present in the database. The service-layer tests already
cover the business logic; this file covers the request lifecycle: a
service that flushes but a route that forgets to commit loses its
work silently, and neither the service test nor the template test
can see it.

Two classes of bug this file is designed to catch:

  1. A write route that flushes without committing. The service
     tests commit explicitly before asserting; the route does not,
     so the request context tears down and discards the work. The
     POST redirects successfully, the follow-up GET 404s, and the
     row is never written. ``test_share_product_create_persists``
     is the canonical example.

  2. A landing page that loses an expected link. The page renders
     with a 200 but is missing an action the user needs — a
     Deposit button, a Register link, a sidebar section. This class
     cannot be caught by the service tests and is expensive to find
     in a browser.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from app.core.tenancy.context import (
    clear_all,
    clear_platform_admin,
    set_platform_admin,
    tenant_context,
)
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User
from app.tenants.members.models import Member
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsProduct
from app.tenants.shares.models import ShareProduct

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_ui_smoke(app):
    """Wipe everything the smoke tests create.

    Duplicated alongside the central wipe in `app/conftest.py`. The
    central wipe is authoritative; this one exists so that a test
    which fails mid-body (leaving rows behind that the next test in
    this file would trip over) gets cleaned by the local fixture's
    teardown even if the central wipe is bypassed for any reason.

    Two bugs in the previous version of this fixture are fixed here:

    1. **The wipe silently deleted nothing.** The old code issued a
       bare `SET LOCAL app.is_platform_admin = 'true'` on a raw
       cursor. The `before_cursor_execute` listener in
       app/core/models/base.py fires before every statement on that
       same connection and re-stamps `SET LOCAL
       app.is_platform_admin = 'false'` — reading the contextvar,
       which was `False` after `clear_all()`. Every DELETE then ran
       with RLS active and filtered every row out. The wipe
       "succeeded" without deleting anything.

       The fix mirrors `_wipe_tenant_tables` in app/conftest.py:
       set the contextvar with `set_platform_admin(True)` so the
       listener issues `SET LOCAL 'true'` before each statement,
       and use `db.engine.begin()` (which the listener respects on
       the same connection) instead of a raw cursor.

    2. **Part 4 loan tables were missing.** `loans`,
       `loan_schedule`, and `loan_transactions` were not in the
       delete list. A row in `loans` FK-references
       `loan_products.id`, so the `DELETE FROM loan_products` in
       the wipe would fail with a FK violation the moment any test
       in this file created a loan. The list now covers the three
       tables in FK-safe order (children of loans first, then
       loans itself, before loan_products).

    Ordering is by FK dependency: children before parents, so that
    on the rare occasion where one DELETE has to fire before another
    (some rows may hold locks), no constraint is tripped. The
    central wipe truncates everything in one statement and does not
    depend on ordering; this list is kept sorted for readability.
    """

    def _wipe():
        clear_all()
        db.session.rollback()

        # Release every connection so nothing else holds a lock the
        # wipe would wait for. Mirrors `_wipe_tenant_tables` in
        # app/conftest.py.
        db.session.remove()
        db.engine.dispose()

        # Set the platform-admin contextvar so the
        # `before_cursor_execute` listener issues `SET LOCAL
        # app.is_platform_admin = 'true'` before every statement.
        # Without this, the listener re-stamps `'false'` and the
        # DELETEs run under RLS, deleting nothing.
        set_platform_admin(True)
        try:
            with db.engine.begin() as conn:
                for stmt in (
                    # Phase 4 Part 4 — loans first. Their children
                    # (transactions, schedule) reference loans.id;
                    # loans references applications, products, and
                    # members. All three tables must clear before
                    # loan_products loses rows.
                    "DELETE FROM loan_transactions",
                    "DELETE FROM loan_schedule",
                    "DELETE FROM loans",
                    # Phase 4 Part 2 — guarantors reference applications
                    "DELETE FROM loan_guarantors",
                    "DELETE FROM loan_applications",
                    # Phase 4 Part 1 — product children, then products
                    "DELETE FROM loan_product_fees",
                    "DELETE FROM loan_product_rates",
                    "DELETE FROM loan_products",
                    "DELETE FROM dividend_allocations",
                    "DELETE FROM dividend_declarations",
                    "DELETE FROM cash_movements",
                    "DELETE FROM cash_sessions",
                    "DELETE FROM share_transactions",
                    "DELETE FROM share_accounts",
                    "DELETE FROM share_products",
                    "DELETE FROM savings_transactions",
                    "DELETE FROM savings_accounts",
                    "DELETE FROM savings_product_rates",
                    "DELETE FROM savings_products",
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
                    "DELETE FROM member_documents",
                    "DELETE FROM beneficiaries",
                    "DELETE FROM next_of_kin",
                    "DELETE FROM members",
                ):
                    conn.execute(text(stmt))
        finally:
            clear_platform_admin()
        clear_all()

    _wipe()
    yield
    _wipe()


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


def _hosted(app, tenant, username, password):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(client, host)


def _create_user(tenant_model, username, role_name, password):
    """Get-or-create a tenant user with the given role."""
    with tenant_context(tenant_model):
        existing = User.query.filter_by(
            tenant_id=tenant_model.id,
            username=username,
        ).first()
        if existing is not None:
            existing.set_password(password)
            existing.active = True
            existing.deleted_at = None
            db.session.commit()
            db.session.expunge(existing)
            return existing

        role = Role.query.filter_by(
            name=role_name,
            tenant_id=None,
        ).first()
        if role is None:
            role = Role(name=role_name, tenant_id=None)
            db.session.add(role)
            db.session.flush()

        u = User(
            tenant_id=tenant_model.id,
            username=username,
            email=f"{username}@example.test",
            role_id=role.id,
            active=True,
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        db.session.expunge(u)
    return u


@pytest.fixture
def admin_client(app, tenant, tenant_model):
    _create_user(
        tenant_model,
        "ui_admin",
        "tenant_admin",
        "pw-12345678",
    )
    return _hosted(app, tenant, "ui_admin", "pw-12345678")


# ---------------------------------------------------------------------------
# Shares — the class of bug that motivated this file
# ---------------------------------------------------------------------------


def test_share_product_create_persists(admin_client, tenant_model):
    """POST creates the product; the redirect target must show it."""
    resp = admin_client.post(
        "/shares/products/new",
        data={
            "code": "UIS1",
            "name": "UI Smoke Product",
            "par_value": "5000.00",
            "minimum_shares": "3",
            "description": "",
            "active": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.get_data(as_text=True)[:400]
    location = resp.headers["Location"]
    assert "/shares/products/" in location

    follow = admin_client.get(location)
    assert follow.status_code == 200, (
        f"redirect target 404s — the product was not committed: " f"{location}"
    )

    with tenant_context(tenant_model):
        rows = (
            db.session.execute(
                select(ShareProduct).where(
                    ShareProduct.code == "uis1",
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1, (
        "shares product POST returned a redirect but the row is not "
        "in the database. The route flushed but did not commit."
    )


# ---------------------------------------------------------------------------
# Savings — the same class of bug, checked on the account-open route
# ---------------------------------------------------------------------------


def test_savings_account_open_persists(admin_client, tenant_model):
    """Open an account via HTTP; the redirect target must render it."""
    with tenant_context(tenant_model):
        # Branch — use the tenant's default, or create one.
        branch = Branch.query.filter_by(
            tenant_id=tenant_model.id,
        ).first()
        if branch is None:
            branch = Branch(
                tenant_id=tenant_model.id,
                code="MAIN",
                name="Main Branch",
                active=True,
            )
            db.session.add(branch)
            db.session.flush()

        # Member — created via the service so encryption helpers run
        # and all required columns are set. The model requires
        # `date_of_birth`; passing None trips a NOT NULL constraint.
        member = MemberService.create(
            tenant_id=tenant_model.id,
            actor_id=None,
            data={
                "first_name": "UI",
                "last_name": "Smoke",
                "phone": "0772000001",
                "date_of_birth": date(1990, 1, 1),
                "branch_id": branch.id,
                "status": "active",
            },
        )
        member_id = member.id

        # Savings product — use an existing one, or create a fresh one.
        product = db.session.query(SavingsProduct).filter_by(tenant_id=tenant_model.id).first()
        if product is None:
            product = SavingsProduct(
                tenant_id=tenant_model.id,
                code="UISMOKE",
                name="UI Smoke Savings",
                interest_method="average_daily_balance",
                interest_rate=Decimal("0.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(product)
            db.session.commit()
        product_id = product.id

    resp = admin_client.post(
        "/savings/accounts/new",
        data={
            "member_id": str(member_id),
            "product_id": str(product_id),
            "account_no": "",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.get_data(as_text=True)[:400]

    follow = admin_client.get(resp.headers["Location"])
    assert follow.status_code == 200, (
        f"account-open redirect target 404s — the account was not "
        f"committed: {resp.headers['Location']}"
    )


# ---------------------------------------------------------------------------
# Sidebar links — the class of bug that "missing button" describes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path,needles",
    # Phase 7 nav/base rewrite sentence-cased heading copy:
    # "Products" -> "Savings products" / "Share products".
    # Use the H1 so removal of the heading is still caught.
    [
        ("/", [b"Savings", b"Shares", b"Cash"]),
        ("/savings/products", [b"<h1>Savings products</h1>"]),
        ("/shares/products", [b"<h1>Share products</h1>"]),
    ],
)
def test_landing_pages_contain_expected_links(
    admin_client,
    path,
    needles,
):
    resp = admin_client.get(path)
    assert resp.status_code == 200, (
        f"{path} returned {resp.status_code} — the sidebar or " f"landing page is broken."
    )
    body = resp.data
    for needle in needles:
        if needle not in body:
            _fp = "dump_" + path.strip("/").replace("/", "_") + ".html"
            with open(_fp, "wb") as _fh:
                _fh.write(body)
            print(f"DUMPED {_fp} len={len(body)}")
        assert needle in body, (
            f"{path} is missing {needle!r} — a nav link or action "
            f"link was removed without a test."
        )


# ---------------------------------------------------------------------------
# Loans — Phase 4 Part 1
# ---------------------------------------------------------------------------


def test_create_loan_product_commits(app, http_client, tenant):
    """POST /loans/products/new, follow the redirect, assert the row.

    The pattern Phase 3 established: the button that triggers a route
    must be present, and the route that saves must commit. A route
    that flushes but does not commit looks like success — the POST
    returns 302 — and the follow-up GET 404s.

    `approval_threshold` is part of the payload because the form's
    `InputRequired` validator rejects the POST when the field is
    absent (WTForms does not fall back to the field default on
    submit). The value chosen is deliberately non-default
    (`250,000` vs the DB `server_default` of `500,000`) so the
    assertion can distinguish "the route committed what was sent"
    from "the row was inserted with the default because
    `product_service` dropped the field on the floor".
    """
    from decimal import Decimal

    from app.tenants.loans.models import LoanProduct

    resp = http_client.post(
        "/loans/products/new",
        data={
            "code": "UI-SMOKE-01",
            "name": "UI Smoke Test Product",
            "interest_method": "flat",
            "interest_rate": "2.50",
            "min_amount": "1000",
            "max_amount": "100000",
            "min_term_months": "1",
            "max_term_months": "12",
            "max_savings_multiple": "3.00",
            "requires_guarantors": "0",
            "penalty_rate_per_day": "0.50",
            "schedule_frequency": "monthly",
            "approval_threshold": "250000.00",
            "active": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:400]

    with app.app_context():
        from sqlalchemy import text

        from app.core.tenancy.context import clear_tenant, set_tenant
        from app.platform.tenants.models import Tenant

        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            p = LoanProduct.query.filter_by(code="UI-SMOKE-01").first()
            assert p is not None, (
                "form posted but row not committed — the route " "flushed without committing"
            )
            assert Decimal(p.approval_threshold) == Decimal("250000.00"), (
                f"approval_threshold was not persisted from the form "
                f"(got {p.approval_threshold!r}). Either the route "
                f"dropped the field, or product_service.create_product "
                f"does not forward it — the column fell back to the "
                f"DB default."
            )
        finally:
            clear_tenant()


def test_create_loan_application_commits(app, http_client, tenant):
    """POST /loans/applications/new, follow redirect, assert row.

    Same class of bug the other smoke tests guard: the button that
    triggers a route must exist, and the route that saves must
    commit. A flush-without-commit route returns 302 and the follow-
    up GET 404s; nothing is written.
    """
    from datetime import UTC, date, datetime
    from decimal import Decimal
    from uuid import uuid4

    from app.conftest import use_tenant
    from app.tenants.loans.models import LoanApplication, LoanProduct
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(
                    tenant_id=tenant["id"],
                    code="MAIN",
                    name="Main",
                    active=True,
                )
                db.session.add(branch)
                db.session.flush()

            member = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Smoke",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )
            sp = SavingsProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if sp is None:
                sp = SavingsProduct(
                    tenant_id=tenant["id"],
                    code="ORDU",
                    name="Ordinary",
                    interest_method="average_daily_balance",
                    interest_rate=Decimal("3.00"),
                    minimum_balance=Decimal("0.00"),
                    monthly_fee=Decimal("0.00"),
                    active=True,
                )
                db.session.add(sp)
                db.session.flush()
            db.session.add(
                SavingsAccount(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    product_id=sp.id,
                    account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                    balance=Decimal("1000000.00"),
                    interest_accrued_unposted=Decimal("0.00"),
                    last_accrual_date=date.today(),
                    status="active",
                    opened_at=datetime.now(UTC),
                )
            )
            lp = LoanProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if lp is None:
                lp = LoanProduct(
                    tenant_id=tenant["id"],
                    code=f"UIAP{uuid4().hex[:4]}",
                    name="UI App Product",
                    interest_method="flat",
                    interest_rate=Decimal("2.500000"),
                    min_amount=Decimal("10000.00"),
                    max_amount=Decimal("5000000.00"),
                    min_term_months=1,
                    max_term_months=24,
                    max_savings_multiple=Decimal("3.00"),
                    requires_guarantors=0,
                    penalty_rate_per_day=Decimal("0.500000"),
                    schedule_frequency="monthly",
                    active=True,
                )
                db.session.add(lp)
            db.session.commit()
            member_id = member.id
            product_id = lp.id

    resp = http_client.post(
        "/loans/applications/new",
        data={
            "member_id": str(member_id),
            "product_id": str(product_id),
            "requested_amount": "150000.00",
            "requested_term_months": "6",
            "purpose": "Smoke test",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            a = LoanApplication.query.filter_by(member_id=member_id).first()
            assert a is not None, (
                "form posted but row not committed — the route " "flushed without committing"
            )


def test_loan_detail_renders_approval_buttons(app, http_client, tenant):
    """Composed-page guard: the Approve / Reject / Review controls appear
    on a submitted application and disappear after approval.

    Catches the class of bug this file exists for (handoff §9): the
    route and service are correct, but the template omits the button
    that would invoke the transition. No service test sees the omission.

    Assertions check for the action *URL* rather than the button
    label. The label "Approve" is a substring of the snapshot label
    "Approval threshold", which renders on every submitted
    application — asserting on the label makes both the "present"
    and "absent" checks pass for the wrong reason.
    """
    from datetime import UTC, date, datetime
    from decimal import Decimal
    from uuid import uuid4

    from app.conftest import use_tenant
    from app.extensions import db
    from app.tenants.loans.models import LoanApplication, LoanProduct
    from app.tenants.loans.services import application_service
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(
                    tenant_id=tenant["id"],
                    code="MAIN",
                    name="Main",
                    active=True,
                )
                db.session.add(branch)
                db.session.flush()

            member = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "UI",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )
            sp = SavingsProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if sp is None:
                sp = SavingsProduct(
                    tenant_id=tenant["id"],
                    code="ORD",
                    name="Ordinary",
                    interest_method="average_daily_balance",
                    interest_rate=Decimal("3.00"),
                    minimum_balance=Decimal("0.00"),
                    monthly_fee=Decimal("0.00"),
                    active=True,
                )
                db.session.add(sp)
                db.session.flush()
            db.session.add(
                SavingsAccount(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    product_id=sp.id,
                    account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                    balance=Decimal("2000000.00"),
                    interest_accrued_unposted=Decimal("0.00"),
                    last_accrual_date=date.today(),
                    status="active",
                    opened_at=datetime.now(UTC),
                )
            )
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"UIAPPR{uuid4().hex[:4]}",
                name="UI Approval Product",
                interest_method="flat",
                interest_rate=Decimal("2.500000"),
                min_amount=Decimal("10000.00"),
                max_amount=Decimal("5000000.00"),
                min_term_months=1,
                max_term_months=24,
                max_savings_multiple=Decimal("5.00"),
                requires_guarantors=0,
                penalty_rate_per_day=Decimal("0.500000"),
                schedule_frequency="monthly",
                approval_threshold=Decimal("500000.00"),
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            member_id, product_id = member.id, lp.id

    resp = http_client.post(
        "/loans/applications/new",
        data={
            "member_id": str(member_id),
            "product_id": str(product_id),
            "requested_amount": "100000.00",
            "requested_term_months": "6",
            "purpose": "UI smoke",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]
    app_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

    # Submit via service so §D4 does not block the subsequent approve.
    with app.app_context():
        with use_tenant(tenant):
            obj = db.session.get(LoanApplication, app_id)
            application_service.submit(obj, actor_id=None)

    review_url = f"/loans/applications/{app_id}/review".encode()
    approve_url = f"/loans/applications/{app_id}/approve".encode()
    reject_url = f"/loans/applications/{app_id}/reject".encode()

    # Submitted state — all three action URLs render.
    detail = http_client.get(f"/loans/applications/{app_id}")
    assert detail.status_code == 200
    body = detail.data
    assert review_url in body, (
        "detail page omits the Start review link on a submitted "
        "application — the transition cannot be invoked from the UI."
    )
    assert approve_url in body, (
        "detail page omits the Approve form action on a submitted "
        "small loan — the transition cannot be invoked from the UI."
    )
    assert reject_url in body, (
        "detail page omits the Reject link on a submitted "
        "application — the transition cannot be invoked from the UI."
    )

    # Approve, then re-fetch — all three action URLs must disappear.
    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    detail = http_client.get(f"/loans/applications/{app_id}")
    assert detail.status_code == 200
    body = detail.data
    assert approve_url not in body, (
        "detail page still shows the Approve action after approval — "
        "stale-state render; the template's state guard is wrong."
    )
    assert reject_url not in body, (
        "detail page still shows the Reject action after approval — "
        "the template's state guard is wrong."
    )
    assert review_url not in body, (
        "detail page still shows the Start review link on an "
        "approved application — the state guard is wrong."
    )


# ---------------------------------------------------------------------------
# Loans — Phase 4 Part 5
# ---------------------------------------------------------------------------


def test_loan_detail_shows_repay_button_for_active_loan(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    """Composed-page guard: Repay button appears on active loan
    detail, disappears once the loan is closed.

    Catches the class of bug the file exists for (handoff §9): the
    route and service are correct, but the template omits the button
    that would invoke the transition. No service test sees the omission.

    `make_disbursed_loan` is a shared fixture in app/conftest.py —
    it chains member → savings → product → application → approve →
    loan → disburse so tests in this file and in test_loan_repayments.py
    do not duplicate the setup.

    Assertions check the action URL, not the button label. "Repay" is
    short and could appear inside other text (e.g. a note about the
    repayment schedule); the URL is unique to the button.
    """
    from app.conftest import use_tenant
    from app.tenants.loans.models import Loan

    loan_id = make_disbursed_loan()

    # Snapshot the outstanding balances so the closing repayment
    # pays exactly what is owed (interest/penalty are zero until
    # Part 6 accrual lands).
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            outstanding = loan.balance_principal + loan.balance_interest + loan.balance_penalty

    repay_url = f"/loans/accounts/{loan_id}/repay".encode()

    # Active loan — button present
    detail = http_client.get(f"/loans/accounts/{loan_id}")
    assert detail.status_code == 200
    assert repay_url in detail.data, (
        "detail page omits the Repay action on an active loan — "
        "the transition cannot be invoked from the UI."
    )

    # Close the loan with a final repayment
    resp = http_client.post(
        f"/loans/accounts/{loan_id}/repay",
        data={
            "amount": str(outstanding),
            "repayment_date": date.today().isoformat(),
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    # Closed loan — button absent
    detail = http_client.get(f"/loans/accounts/{loan_id}")
    assert detail.status_code == 200
    assert repay_url not in detail.data, (
        "detail page still shows the Repay action on a closed loan — "
        "the template's state guard is wrong."
    )
