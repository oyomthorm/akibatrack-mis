"""Loan service tests (Phase 4 Part 4).

Follows the app.app_context() + use_tenant() pattern established in
test_loan_applications.py. Fixtures return primitives (ids), not ORM
instances — the app context does not survive the fixture's yield.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.models import JournalEntry
from app.tenants.loans.models import (
    Loan,
    LoanApplication,
    LoanProduct,
    LoanSchedule,
    LoanTransaction,
)
from app.tenants.loans.services import loan_service
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch

ZERO = Decimal("0.00")


# ---------------------------------------------------------------------------
# Setup helpers
# ---------------------------------------------------------------------------


def _setup(app, tenant, *, method="declining_balance", rate="2.000000"):
    """Create one member and one loan product in `tenant`.

    Returns (member_id, product_id) — both primitives.
    """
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
                    "first_name": "Loan",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )

            product = LoanProduct(
                tenant_id=tenant["id"],
                code=f"LP{uuid4().hex[:6]}",
                name="Test Loan",
                interest_method=method,
                interest_rate=Decimal(rate),
                min_amount=Decimal("10000.00"),
                max_amount=Decimal("5000000.00"),
                min_term_months=1,
                max_term_months=36,
                max_savings_multiple=Decimal("3.00"),
                requires_guarantors=0,
                penalty_rate_per_day=Decimal("0.500000"),
                schedule_frequency="monthly",
                approval_threshold=Decimal("500000.00"),
                active=True,
            )
            db.session.add(product)
            db.session.commit()
            return member.id, product.id


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def approved_application(app, tenant):
    """Approved application id, ready for `create_from_application`.

    Constructed directly rather than via the HTTP approval flow because
    Part 3's test_loan_approval.py already proves the approve path
    end-to-end. These tests exercise Part 4, not the approval workflow.
    """
    member_id, product_id = _setup(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            application = LoanApplication(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=12,
                status="approved",
            )
            db.session.add(application)
            db.session.commit()
            return application.id


@pytest.fixture
def disbursed_loan(app, tenant, approved_application):
    """Disbursed loan id. First installment due 30 days after disbursement."""
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, approved_application)
            loan = loan_service.create_from_application(application)
            loan_service.disburse(
                loan,
                disbursement_date=date(2026, 10, 18),
                first_due_date=date(2026, 11, 17),
            )
            db.session.commit()
            return loan.id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_create_from_approved_application(app, tenant, approved_application):
    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, approved_application)
            loan = loan_service.create_from_application(application)
            db.session.commit()
            assert loan.status == "pending_disbursement"
            assert loan.balance_principal == ZERO
            assert loan.principal == application.requested_amount
            assert loan.term_months == application.requested_term_months


def test_disburse_posts_balanced_journal(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            assert loan.status == "active"
            assert loan.balance_principal == loan.principal

            txn = (
                db.session.query(LoanTransaction)
                .filter_by(loan_id=loan.id, kind="disbursement")
                .one()
            )
            je = (
                db.session.query(JournalEntry)
                .filter_by(source_kind="loans.disbursement", source_id=txn.id)
                .one()
            )
            assert je.total_debit == je.total_credit == loan.principal


def test_disburse_creates_schedule_that_closes_to_zero(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            rows = (
                db.session.query(LoanSchedule)
                .filter_by(loan_id=loan.id)
                .order_by(LoanSchedule.installment_no)
                .all()
            )
            assert len(rows) == loan.term_months
            assert sum(r.principal_due for r in rows) == loan.principal
            assert rows[-1].principal_due == loan.principal - sum(
                r.principal_due for r in rows[:-1]
            )


def test_disburse_twice_refused(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            with pytest.raises(loan_service.LoanServiceError):
                loan_service.disburse(
                    loan,
                    disbursement_date=date(2026, 10, 18),
                    first_due_date=date(2026, 11, 17),
                )


def test_close_requires_zero_balance(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            with pytest.raises(loan_service.LoanServiceError):
                loan_service.close(loan)


def test_close_when_paid(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            loan.balance_principal = ZERO
            loan.balance_interest = ZERO
            loan.balance_penalty = ZERO
            loan_service.close(loan)
            db.session.commit()
            assert loan.status == "closed"


def test_closed_loan_refuses_repayment(app, tenant, disbursed_loan):
    """Exit criterion 4, part 2 — a closed loan refuses repayment."""
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            loan.balance_principal = ZERO
            loan.balance_interest = ZERO
            loan.balance_penalty = ZERO
            loan_service.close(loan)
            db.session.commit()
            with pytest.raises(loan_service.LoanServiceError):
                loan_service.assert_repayable(loan)


def test_write_off_posts_two_entries_when_both_balances(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            loan.balance_interest = Decimal("500.00")
            loan.balance_penalty = Decimal("100.00")
            loan_service.write_off(loan, reason="member defaulted", actor_id=1)
            db.session.commit()

            assert loan.status == "written_off"
            assert loan.balance_principal == ZERO
            assert loan.balance_interest == ZERO
            assert loan.balance_penalty == ZERO

            txn = (
                db.session.query(LoanTransaction).filter_by(loan_id=loan.id, kind="writeoff").one()
            )
            entries = (
                db.session.query(JournalEntry)
                .filter_by(source_kind="loans.writeoff", source_id=txn.id)
                .all()
            )
            assert len(entries) == 2
            for je in entries:
                assert je.total_debit == je.total_credit


def test_written_off_loan_refuses_disbursement(app, tenant, disbursed_loan):
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, disbursed_loan)
            loan_service.write_off(loan, reason="test")
            db.session.commit()
            with pytest.raises(loan_service.LoanServiceError):
                loan_service.disburse(
                    loan,
                    disbursement_date=date(2026, 10, 18),
                    first_due_date=date(2026, 11, 17),
                )


def test_balanced_after_every_loan_operation(app, tenant, disbursed_loan):
    """Exit criterion 3 for Part 4 — every loans.* entry is balanced."""
    with app.app_context():
        with use_tenant(tenant):
            entries = (
                db.session.query(JournalEntry)
                .filter(JournalEntry.source_kind.like("loans.%"))
                .all()
            )
            assert entries, "expected at least the disbursement entry"
            for je in entries:
                assert je.total_debit == je.total_credit
