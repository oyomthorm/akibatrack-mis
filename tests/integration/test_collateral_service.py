"""Service tests for loan collateral_service (ADR-0053 D7, Phase 10.1)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import Loan, LoanApplication, LoanProduct
from app.tenants.loans.services import collateral_service as cs
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


def _setup_member_product_application(app, http_client, tenant):
    """Create one member, savings product, loan product, one draft application.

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
                    minimum_balance=Decimal("0.00"),
                    monthly_fee=Decimal("0.00"),
                    active=True,
                )
                db.session.add(sp)
                db.session.flush()

            member = MemberService.create(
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
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"C{uuid4().hex[:6]}",
                name="Collateral Loan",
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
            member_id, product_id = member.id, lp.id

    resp = http_client.post(
        "/loans/applications/new",
        data={
            "member_id": str(member_id),
            "product_id": str(product_id),
            "requested_amount": "200000.00",
            "requested_term_months": "6",
            "purpose": "Collateral test",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]
    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(member_id=member_id)
                .order_by(LoanApplication.id.desc())
                .first()
                .id
            )
    return member_id, product_id, app_id


def test_create_for_application_happy(app, http_client, tenant):
    _, _, app_id = _setup_member_product_application(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            c = cs.create_for_application(
                application,
                kind="title_deed",
                description="Land title Kyadondo Block 100",
                owner_name="John Doe",
                estimated_value=Decimal("5000000.00"),
                registration_number="KD-100-200",
            )
            assert c.id is not None
            assert c.loan_application_id == app_id
            assert c.loan_id is None
            assert c.is_charged is False
            assert c.collateral_kind == "title_deed"
            assert c.released_at is None
            assert c.foreclosed_at is None


def test_create_for_application_invalid_kind(app, http_client, tenant):
    _, _, app_id = _setup_member_product_application(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            with pytest.raises(cs.CollateralError) as exc:
                cs.create_for_application(
                    application,
                    kind="unknown_kind",
                    description="x",
                    owner_name="y",
                )
            assert exc.value.code == "invalid_kind"


def test_create_for_application_wrong_status(app, http_client, tenant):
    _, _, app_id = _setup_member_product_application(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            application.status = "rejected"
            db.session.commit()
            with pytest.raises(cs.CollateralError) as exc:
                cs.create_for_application(
                    application,
                    kind="title_deed",
                    description="x",
                    owner_name="y",
                )
            assert exc.value.code == "application_not_editable"


def test_create_for_loan_happy(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="Toyota Hilux UAX 123A",
                owner_name="Jane Doe",
                estimated_value=Decimal("80000000.00"),
            )
            assert c.id is not None
            assert c.loan_application_id is None
            assert c.loan_id == loan_id
            assert c.is_charged is True
            assert c.collateral_kind == "vehicle"


def test_create_for_loan_terminal_loan(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            loan.status = "closed"
            db.session.commit()
            with pytest.raises(cs.CollateralError) as exc:
                cs.create_for_loan(
                    loan,
                    kind="vehicle",
                    description="x",
                    owner_name="y",
                )
            assert exc.value.code == "loan_terminal"


def test_attach_to_loan_transfers(app, http_client, tenant):
    from datetime import timedelta

    from app.tenants.loans.models import Loan

    _, product_id, app_id = _setup_member_product_application(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            c = cs.create_for_application(
                application,
                kind="title_deed",
                description="x",
                owner_name="y",
                estimated_value=Decimal("100000.00"),
            )
            c_id = c.id

            loan = Loan(
                tenant_id=tenant["id"],
                member_id=application.member_id,
                product_id=product_id,
                application_id=application.id,
                principal=Decimal("200000.00"),
                interest_rate=Decimal("2.500000"),
                interest_method="flat",
                term_months=6,
                status="active",
                balance_principal=Decimal("200000.00"),
                disbursed_at=datetime.now(UTC),
                maturity_date=date.today() + timedelta(days=180),
            )
            db.session.add(loan)
            db.session.commit()
            loan_id = loan.id

            cs.attach_to_loan(c, loan=loan, actor_id=None)
            db.session.refresh(c)
            assert c.loan_application_id is None
            assert c.loan_id == loan_id
            assert c.id == c_id
            assert c.is_charged is True


def test_attach_to_loan_idempotent(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
                estimated_value=Decimal("100000.00"),
            )
            cs.attach_to_loan(c, loan=loan, actor_id=None)
            cs.attach_to_loan(c, loan=loan, actor_id=None)
            db.session.refresh(c)
            assert c.loan_id == loan_id
            assert c.is_charged is True


def test_release_happy(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
                estimated_value=Decimal("100000.00"),
            )
            cs.release(c, actor_id=42, reason="Loan repaid")
            db.session.refresh(c)
            assert c.released_at is not None
            assert c.released_by_user_id == 42
            assert c.is_charged is False
            assert "Released by user 42" in c.notes


def test_release_refuses_if_already_released(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
            )
            cs.release(c, actor_id=1, reason="first")
            with pytest.raises(cs.CollateralError) as exc:
                cs.release(c, actor_id=2, reason="second")
            assert exc.value.code == "already_released"


def test_mark_foreclosed_sets_deadline(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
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
            # Session-TZ-independent: production emits KLA calendar-date,
            # compare against KLA-normalized foreclosed_at date.
            kla = ZoneInfo("Africa/Kampala")
            delta_days = (c.disposal_deadline - c.foreclosed_at.astimezone(kla).date()).days
            assert delta_days == 365, f"Expected 365-day disposal window, got {delta_days}"
            assert c.is_charged is False


def test_coverage_ratio_no_collateral(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan()
    with app.app_context():
        with use_tenant(tenant):
            r = cs.coverage_ratio_for_loan(loan_id)
            assert r == Decimal("0")


def test_coverage_ratio_with_value(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan(principal="100000.00")
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
                estimated_value=Decimal("150000.00"),
            )
            r = cs.coverage_ratio_for_loan(loan_id)
            assert r == Decimal("1.5000"), f"got {r}"


def test_coverage_ratio_released_excluded(app, http_client, tenant, make_disbursed_loan):
    loan_id = make_disbursed_loan(principal="100000.00")
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            c = cs.create_for_loan(
                loan,
                kind="vehicle",
                description="x",
                owner_name="y",
                estimated_value=Decimal("150000.00"),
            )
            cs.release(c, actor_id=1, reason="repaid")
            r = cs.coverage_ratio_for_loan(loan_id)
            assert r == Decimal("0"), f"released should be excluded; got {r}"


def test_rls_isolation_between_tenants(app, http_client, tenant):
    """C-tenant cannot see A-tenant's collateral rows."""
    from app.platform.tenants.services.provisioning_service import ProvisioningService

    member_a, product_a, app_a = _setup_member_product_application(app, http_client, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_a)
            c_a = cs.create_for_application(
                application,
                kind="title_deed",
                description="x",
                owner_name="y",
                estimated_value=Decimal("100000.00"),
            )
            c_a_id = c_a.id

    tenant_b, _ = ProvisioningService.create(
        slug=f"b-{uuid4().hex[:8]}",
        name="Tenant B",
        edition="sacco",
        admin_email=f"admin-{uuid4().hex[:6]}@b.ug",
        admin_password="test-password-123",
    )
    with app.app_context():
        with use_tenant({"id": tenant_b.id, "slug": tenant_b.slug}):
            got = cs.get(c_a_id)
            assert got is None, "RLS leak: tenant B can see tenant A's collateral"
