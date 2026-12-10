"""HTTP tests for /loans/accounts/ (Phase 4 Part 4)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import (
    Loan,
    LoanApplication,
    LoanProduct,
    LoanSchedule,
    LoanTransaction,
)
from app.tenants.loans.services import application_service
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


@pytest.fixture
def make_approved_application(app, http_client, tenant):
    """Create member + product + application, submit, approve (as admin)."""

    def _make(*, amount="150000.00"):
        with app.app_context():
            with use_tenant(tenant):
                branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
                if branch is None:
                    branch = Branch(tenant_id=tenant["id"], code="MAIN", name="Main", active=True)
                    db.session.add(branch)
                    db.session.flush()
                member = MemberService.create(
                    tenant_id=tenant["id"],
                    actor_id=None,
                    data={
                        "first_name": "Loan",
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
                    code=f"LN{uuid4().hex[:4]}",
                    name="Loan Account Test Product",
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
                "requested_amount": amount,
                "requested_term_months": "6",
                "purpose": "Loan account test",
            },
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303)
        app_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

        # Submit via service so §D4 does not block approval.
        with app.app_context():
            with use_tenant(tenant):
                obj = db.session.get(LoanApplication, app_id)
                application_service.submit(obj, actor_id=None)

        # Approve via HTTP (as tenant_admin from http_client).
        resp = http_client.post(
            f"/loans/applications/{app_id}/approve",
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303)
        with app.app_context():
            with use_tenant(tenant):
                assert db.session.get(LoanApplication, app_id).status == "approved"
        return app_id

    return _make


def _loan_status(app, tenant, loan_id):
    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(Loan, loan_id).status


def test_list_renders(app, http_client, tenant):
    resp = http_client.get("/loans/accounts/")
    assert resp.status_code == 200


def test_create_loan_from_approved_application(
    app,
    http_client,
    tenant,
    make_approved_application,
):
    app_id = make_approved_application()
    resp = http_client.post(
        f"/loans/accounts/from-application/{app_id}",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            loan = Loan.query.filter_by(application_id=app_id).one()
            assert loan.status == "pending_disbursement"
            assert loan.principal == Decimal("150000.00")


def test_duplicate_creation_refused(
    app,
    http_client,
    tenant,
    make_approved_application,
):
    app_id = make_approved_application()
    resp1 = http_client.post(
        f"/loans/accounts/from-application/{app_id}",
        follow_redirects=False,
    )
    assert resp1.status_code in (302, 303)
    resp2 = http_client.post(
        f"/loans/accounts/from-application/{app_id}",
        follow_redirects=False,
    )
    assert resp2.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            count = Loan.query.filter_by(application_id=app_id).count()
            assert count == 1, f"duplicate loan created; count={count}"


def test_disburse_activates_and_posts_gl(
    app,
    http_client,
    tenant,
    make_approved_application,
):
    app_id = make_approved_application()
    http_client.post(
        f"/loans/accounts/from-application/{app_id}",
        follow_redirects=False,
    )
    with app.app_context():
        with use_tenant(tenant):
            loan = Loan.query.filter_by(application_id=app_id).one()
            loan_id = loan.id

    d1 = date.today()
    d2 = d1 + timedelta(days=30)
    resp = http_client.post(
        f"/loans/accounts/{loan_id}/disburse",
        data={
            "disbursement_date": d1.isoformat(),
            "first_due_date": d2.isoformat(),
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            assert loan.status == "active"
            assert loan.disbursed_at is not None
            assert loan.maturity_date is not None
            sched = LoanSchedule.query.filter_by(loan_id=loan_id).all()
            assert len(sched) == 6
            assert sum(s.principal_due for s in sched) == loan.principal
            txn = LoanTransaction.query.filter_by(
                loan_id=loan_id,
                kind="disbursement",
            ).one()
            assert txn.amount == loan.principal
            app_obj = db.session.get(LoanApplication, app_id)
            assert app_obj.status == "disbursed", (
                f"application stayed {app_obj.status!r}; " f"ADR-0036 §D3 requires 'disbursed'"
            )


def test_disburse_refused_from_active(
    app,
    http_client,
    tenant,
    make_approved_application,
):
    app_id = make_approved_application()
    http_client.post(
        f"/loans/accounts/from-application/{app_id}",
        follow_redirects=False,
    )
    with app.app_context():
        with use_tenant(tenant):
            loan_id = Loan.query.filter_by(application_id=app_id).one().id

    d1 = date.today()
    d2 = d1 + timedelta(days=30)
    http_client.post(
        f"/loans/accounts/{loan_id}/disburse",
        data={"disbursement_date": d1.isoformat(), "first_due_date": d2.isoformat()},
        follow_redirects=False,
    )
    resp = http_client.post(
        f"/loans/accounts/{loan_id}/disburse",
        data={"disbursement_date": d1.isoformat(), "first_due_date": d2.isoformat()},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _loan_status(app, tenant, loan_id) == "active"
