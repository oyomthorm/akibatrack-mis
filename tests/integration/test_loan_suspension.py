"""Suspend / resume (ADR-0036 §D4, §D7, §D10).

Freezes DPD, refuses repayment, and persists the reason. The interest
and penalty engines already exclude `suspended` from their filter —
verified here by a run that sees nothing.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.loans.models import Loan, LoanApplication
from app.tenants.loans.services import (
    accrual_service,
    loan_service,
    penalty_service,
)


def _activate(app, tenant):
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def _resolve_loan(result) -> Loan:
    if isinstance(result, Loan):
        return result
    if isinstance(result, int):
        loan = db.session.get(Loan, result)
        if loan is not None:
            return loan
        app_row = db.session.get(LoanApplication, result)
        if app_row is not None:
            loan = db.session.query(Loan).filter_by(application_id=app_row.id).first()
            if loan is not None:
                return loan
    raise RuntimeError(f"could not resolve make_disbursed_loan return {result!r}")


@pytest.fixture
def make_test_loan(make_disbursed_loan):
    def _make(*, principal=Decimal("100000"), dpd=0):
        loan = _resolve_loan(make_disbursed_loan(principal=principal))
        loan.disbursed_at = datetime(2025, 11, 1, tzinfo=UTC)
        if dpd > 0:
            for inst in loan.schedule:
                inst.due_date = date.fromordinal(date(2026, 1, 31).toordinal() - dpd)
            loan.days_past_due = dpd
            loan.status = "in_arrears"
        db.session.flush()
        return loan

    return _make


def test_suspend_requires_reason(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=10)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        with pytest.raises(loan_service.LoanServiceError, match="suspend reason"):
            loan_service.suspend(loan, reason="", actor_id=None)


def test_suspend_from_in_arrears(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=45)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Natural disaster", actor_id=None)
        db.session.commit()

        db.session.refresh(loan)
        assert loan.status == "suspended"
        assert loan.status_reason == "Natural disaster"
        assert loan.status_reason_code == "suspend"
        assert loan.status_changed_at is not None
        assert loan.days_past_due == 45  # frozen


def test_suspended_loan_refuses_repayment(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=10)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Pause", actor_id=None)
        db.session.commit()

        from app.tenants.loans.services import repayment_service

        with pytest.raises(loan_service.LoanServiceError, match="cannot accept repayment"):
            repayment_service.post(loan, amount=Decimal("1000"), posting_date=date.today())


def test_suspended_loan_does_not_accrue(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=10)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Pause", actor_id=None)
        db.session.commit()

        before_interest = loan.balance_interest
        before_penalty = loan.balance_penalty

        for day in range(2, 32):
            accrual_service.run_accrual(as_of=date(2026, 1, day))
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == before_interest
        assert loan.balance_penalty == before_penalty
        assert loan.days_past_due == 10  # still frozen


def test_resume_to_active_when_current(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=0)  # current, active
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Pause", actor_id=None)
        db.session.commit()
        assert loan.status == "suspended"

        loan_service.resume(loan, reason="Back to normal", actor_id=None)
        db.session.commit()

        db.session.refresh(loan)
        assert loan.status == "active"
        assert loan.status_reason_code == "resume"


def test_resume_to_in_arrears_when_still_behind(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=45)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Pause", actor_id=None)
        db.session.commit()

        loan_service.resume(loan, reason="Pause over", actor_id=None)
        db.session.commit()

        db.session.refresh(loan)
        assert loan.status == "in_arrears"
        assert loan.days_past_due == 45


def test_suspended_loan_can_be_written_off(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(dpd=400)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        loan_service.suspend(loan, reason="Pause", actor_id=None)
        db.session.commit()

        loan_service.write_off(loan, reason="Board decision", actor_id=None)
        db.session.commit()

        db.session.refresh(loan)
        assert loan.status == "written_off"
