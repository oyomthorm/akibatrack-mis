"""HTTP tests for collateral routes under /loans/ (Phase 10.1 Step 6f)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import Loan, LoanApplication, LoanCollateral, LoanProduct
from app.tenants.loans.services import collateral_service as cs
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


def _setup_app(app, http_client, tenant):
    """Create member, savings product, loan product, one draft application.

    Returns (member_id, product_id, application_id).
    """
    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(tenant_id=tenant["id"], code="MAIN", name="Main", active=True)
                db.session.add(branch)
                db.session.flush()
            sp = SavingsProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if sp is None:
                sp = SavingsProduct(
                    tenant_id=tenant["id"],
                    code="ORDG",
                    name="Ordinary",
                    interest_method="average_daily_balance",
                    interest_rate=Decimal("3.00"),
                    minimum_balance=Decimal("0"),
                    monthly_fee=Decimal("0"),
                    active=True,
                )
                db.session.add(sp)
                db.session.flush()
            m = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Coll",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )
            db.session.add(
                SavingsAccount(
                    tenant_id=tenant["id"],
                    member_id=m.id,
                    product_id=sp.id,
                    account_no=f"SAV-{m.id}-{uuid4().hex[:4]}",
                    balance=Decimal("1000000"),
                    interest_accrued_unposted=Decimal("0"),
                    last_accrual_date=date.today(),
                    status="active",
                    opened_at=datetime.now(UTC),
                )
            )
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"C{uuid4().hex[:6]}",
                name="C Loan",
                interest_method="flat",
                interest_rate=Decimal("2.5"),
                min_amount=Decimal("10000"),
                max_amount=Decimal("5000000"),
                min_term_months=1,
                max_term_months=24,
                max_savings_multiple=Decimal("3"),
                requires_guarantors=0,
                penalty_rate_per_day=Decimal("0.5"),
                schedule_frequency="monthly",
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            mid, pid = m.id, lp.id

    resp = http_client.post(
        "/loans/applications/new",
        data={
            "member_id": str(mid),
            "product_id": str(pid),
            "requested_amount": "200000.00",
            "requested_term_months": "6",
            "purpose": "collateral test",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]
    with app.app_context():
        with use_tenant(tenant):
            aid = (
                LoanApplication.query.filter_by(member_id=mid)
                .order_by(LoanApplication.id.desc())
                .first()
                .id
            )
    return mid, pid, aid


def test_collateral_list_empty(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    resp = http_client.get(
        f"/loans/applications/{app_id}/collateral",
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert b"No collateral recorded" in resp.data


def test_collateral_list_with_one(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            cs.create_for_application(
                application,
                kind="title_deed",
                description="Land title Kyadondo 100",
                owner_name="John Doe",
                estimated_value=Decimal("5000000"),
            )
    resp = http_client.get(
        f"/loans/applications/{app_id}/collateral",
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert b"Land title Kyadondo 100" in resp.data
    assert b"John Doe" in resp.data


def test_collateral_new_form_renders(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    resp = http_client.get(
        f"/loans/applications/{app_id}/collateral/new",
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert b"Add Collateral" in resp.data
    assert b"Save Collateral" in resp.data


def test_collateral_new_post_creates(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    resp = http_client.post(
        f"/loans/applications/{app_id}/collateral/new",
        data={
            "collateral_kind": "vehicle",
            "description": "Toyota Hilux UAX 123A",
            "owner_name": "Jane Doe",
            "estimated_value": "80000000",
            "is_insured": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            c = LoanCollateral.query.filter_by(loan_application_id=app_id).first()
            assert c is not None
            assert c.collateral_kind == "vehicle"
            assert c.owner_name == "Jane Doe"
            assert c.is_charged is False


def test_collateral_new_post_invalid(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    resp = http_client.post(
        f"/loans/applications/{app_id}/collateral/new",
        data={
            "collateral_kind": "title_deed",
            "description": "Something",
            # owner_name intentionally missing
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200  # re-renders form
    with app.app_context():
        with use_tenant(tenant):
            count = LoanCollateral.query.filter_by(loan_application_id=app_id).count()
            assert count == 0


def test_collateral_detail_renders(app, http_client, tenant):
    _, _, app_id = _setup_app(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            c = cs.create_for_application(
                application,
                kind="title_deed",
                description="Land title Kyadondo 100",
                owner_name="John Doe",
                estimated_value=Decimal("5000000"),
            )
            c_id = c.id
    resp = http_client.get(f"/loans/collateral/{c_id}", follow_redirects=False)
    assert resp.status_code == 200
    assert b"John Doe" in resp.data
    assert b"Land title Kyadondo 100" in resp.data


def test_collateral_detail_404(app, http_client, tenant):
    resp = http_client.get("/loans/collateral/999999", follow_redirects=False)
    assert resp.status_code == 404


def test_collateral_release_post(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(loan, kind="vehicle", description="x", owner_name="y")
            c_id = c.id
    resp = http_client.post(f"/loans/collateral/{c_id}/release", follow_redirects=False)
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            c = db.session.get(LoanCollateral, c_id)
            assert c.released_at is not None
            assert c.is_charged is False


def test_collateral_foreclose_post(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(loan, kind="vehicle", description="x", owner_name="y")
            c_id = c.id
    resp = http_client.post(f"/loans/collateral/{c_id}/foreclose", follow_redirects=False)
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            c = db.session.get(LoanCollateral, c_id)
            assert c.foreclosed_at is not None
            assert c.disposal_deadline is not None


def test_collateral_attach_post(app, http_client, tenant, make_disbursed_loan):
    _, _, app_id = _setup_app(app, http_client, tenant)
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            c = cs.create_for_application(
                application,
                kind="title_deed",
                description="x",
                owner_name="y",
                estimated_value=Decimal("100000"),
            )
            c_id = c.id
    resp = http_client.post(
        f"/loans/collateral/{c_id}/attach",
        data={"loan_id": str(loan_id)},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            c = db.session.get(LoanCollateral, c_id)
            assert c.loan_id == loan_id
            assert c.loan_application_id is None
            assert c.is_charged is True
