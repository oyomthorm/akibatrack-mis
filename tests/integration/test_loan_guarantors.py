"""HTTP tests for guarantor routes under /loans/."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanGuarantor, LoanProduct
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


def _setup_two_members_and_product(app, tenant):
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

            applicant = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Applicant",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )
            guarantor = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Guarantor",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )

            for m in (applicant, guarantor):
                db.session.add(
                    SavingsAccount(
                        tenant_id=tenant["id"],
                        member_id=m.id,
                        product_id=sp.id,
                        account_no=f"SAV-{m.id}-{uuid4().hex[:4]}",
                        balance=Decimal("1000000.00"),
                        interest_accrued_unposted=Decimal("0.00"),
                        last_accrual_date=date.today(),
                        status="active",
                        opened_at=datetime.now(UTC),
                    )
                )

            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"G{uuid4().hex[:6]}",
                name="Guarantor Loan",
                interest_method="flat",
                interest_rate=Decimal("2.500000"),
                min_amount=Decimal("10000.00"),
                max_amount=Decimal("5000000.00"),
                min_term_months=1,
                max_term_months=24,
                max_savings_multiple=Decimal("3.00"),
                requires_guarantors=1,
                penalty_rate_per_day=Decimal("0.500000"),
                schedule_frequency="monthly",
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return applicant.id, guarantor.id, lp.id


def _create_application_via_http(http_client, applicant_id, product_id):
    resp = http_client.post(
        "/loans/applications/new",
        data={
            "member_id": str(applicant_id),
            "product_id": str(product_id),
            "requested_amount": "200000.00",
            "requested_term_months": "6",
            "purpose": "Guarantor test",
        },
        follow_redirects=False,
    )
    return resp.headers["Location"]


def test_add_guarantor_via_http(app, http_client, tenant):
    applicant_id, guarantor_id, product_id = _setup_two_members_and_product(
        app,
        tenant,
    )
    _create_application_via_http(http_client, applicant_id, product_id)

    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(
                    member_id=applicant_id,
                )
                .first()
                .id
            )

    resp = http_client.post(
        f"/loans/applications/{app_id}/guarantors/new",
        data={
            "member_id": str(guarantor_id),
            "pledged_amount": "100000.00",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            g = LoanGuarantor.query.filter_by(
                application_id=app_id,
                member_id=guarantor_id,
            ).first()
            assert g is not None
            assert g.status == "proposed"


def test_accept_guarantor_via_http(app, http_client, tenant):
    applicant_id, guarantor_id, product_id = _setup_two_members_and_product(
        app,
        tenant,
    )
    _create_application_via_http(http_client, applicant_id, product_id)

    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(
                    member_id=applicant_id,
                )
                .first()
                .id
            )

    http_client.post(
        f"/loans/applications/{app_id}/guarantors/new",
        data={"member_id": str(guarantor_id), "pledged_amount": "100000.00"},
        follow_redirects=False,
    )

    with app.app_context():
        with use_tenant(tenant):
            g_id = LoanGuarantor.query.filter_by(application_id=app_id).first().id

    resp = http_client.post(
        f"/loans/guarantors/{g_id}/accept",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            g = db.session.get(LoanGuarantor, g_id)
            assert g.status == "accepted"


def test_decline_guarantor_via_http(app, http_client, tenant):
    applicant_id, guarantor_id, product_id = _setup_two_members_and_product(
        app,
        tenant,
    )
    _create_application_via_http(http_client, applicant_id, product_id)

    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(
                    member_id=applicant_id,
                )
                .first()
                .id
            )

    http_client.post(
        f"/loans/applications/{app_id}/guarantors/new",
        data={"member_id": str(guarantor_id), "pledged_amount": "100000.00"},
        follow_redirects=False,
    )

    with app.app_context():
        with use_tenant(tenant):
            g_id = LoanGuarantor.query.filter_by(application_id=app_id).first().id

    resp = http_client.post(
        f"/loans/guarantors/{g_id}/decline",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            g = db.session.get(LoanGuarantor, g_id)
            assert g.status == "declined"


def test_remove_guarantor_via_http(app, http_client, tenant):
    applicant_id, guarantor_id, product_id = _setup_two_members_and_product(
        app,
        tenant,
    )
    _create_application_via_http(http_client, applicant_id, product_id)

    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(
                    member_id=applicant_id,
                )
                .first()
                .id
            )

    http_client.post(
        f"/loans/applications/{app_id}/guarantors/new",
        data={"member_id": str(guarantor_id), "pledged_amount": "100000.00"},
        follow_redirects=False,
    )

    with app.app_context():
        with use_tenant(tenant):
            g_id = LoanGuarantor.query.filter_by(application_id=app_id).first().id

    resp = http_client.post(
        f"/loans/applications/{app_id}/guarantors/{g_id}/delete",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            g = db.session.get(LoanGuarantor, g_id)
            assert g is None


def test_self_guarantee_refused(app, http_client, tenant):
    applicant_id, _guarantor_id, product_id = _setup_two_members_and_product(
        app,
        tenant,
    )
    _create_application_via_http(http_client, applicant_id, product_id)

    with app.app_context():
        with use_tenant(tenant):
            app_id = (
                LoanApplication.query.filter_by(
                    member_id=applicant_id,
                )
                .first()
                .id
            )

    resp = http_client.post(
        f"/loans/applications/{app_id}/guarantors/new",
        data={"member_id": str(applicant_id), "pledged_amount": "100000.00"},
        follow_redirects=False,
    )
    # The route rejects via flash + redirect; the row is not created.
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            g = LoanGuarantor.query.filter_by(
                application_id=app_id,
                member_id=applicant_id,
            ).first()
            assert g is None
