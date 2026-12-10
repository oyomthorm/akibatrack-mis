"""Integration tests for ``apply_penalties_all_tenants`` (ADR-0053 D9).

Mirrors ``test_loan_penalty.py`` setup: pins ``disbursed_at`` to 2025-11-01
and backdates every schedule installment to 2025-12-01 so any 2026 ``as_of``
is past grace and produces a nonzero penalty at month-end. Structural
assertions (> 0) because exact figures depend on schedule internals.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tasks.penalty_tasks import apply_penalties_all_tenants
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.loans.models import Loan, LoanApplication


def _activate(app, tenant):
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def _gl_balance(code: str, tenant_id: int) -> Decimal:
    gl = db.session.query(GLAccount).filter_by(tenant_id=tenant_id, code=code).first()
    if gl is None:
        return Decimal("0")
    dr, cr = (
        db.session.query(
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0),
        )
        .filter(
            JournalLine.tenant_id == tenant_id,
            JournalLine.account_id == gl.id,
        )
        .first()
    )
    return Decimal(str(dr)) - Decimal(str(cr))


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
        raise RuntimeError(
            f"make_disbursed_loan returned {result!r}; could not "
            f"resolve to a Loan by id or application_id."
        )
    raise TypeError(f"make_disbursed_loan returned {type(result).__name__}: {result!r}")


@pytest.fixture
def make_overdue_loan(make_disbursed_loan):
    """Adapter over ``make_disbursed_loan`` for penalty tests."""

    def _make(
        *,
        principal=Decimal("100000"),
        penalty_rate=Decimal("2"),
    ) -> Loan:
        loan = _resolve_loan(make_disbursed_loan(principal=principal))

        loan.disbursed_at = datetime(2025, 11, 1, tzinfo=UTC)
        loan.last_penalty_date = None
        loan.days_past_due = 0
        loan.penalty_rate_per_day = penalty_rate
        loan.grace_days = 0
        loan.penalty_cap_percent = None
        loan.penalty_accrued_unposted = Decimal("0.000000")
        loan.penalty_accrued_total = Decimal("0.00")

        for inst in loan.schedule:
            inst.due_date = date(2025, 12, 1)

        db.session.flush()
        return loan

    return _make


def test_task_loops_all_tenants(app, tenant):
    result = apply_penalties_all_tenants(as_of=date(2026, 1, 31))
    assert result["tenants_scanned"] >= 1
    assert result["errors"] == []


def test_active_loan_gets_penalty_posted(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()
        loan_id = loan.id

    result = apply_penalties_all_tenants(as_of=date(2026, 1, 31))
    assert result["total_processed"] >= 1
    assert result["total_posted"] >= 1

    with app.app_context():
        _activate(app, tenant)
        loan = db.session.get(Loan, loan_id)
        assert loan.balance_penalty > 0
        assert loan.days_past_due > 0
        # GL: DR 1110 (receivable), CR 4020 (penalty income).
        assert _gl_balance("1110", tenant["id"]) > 0
        assert _gl_balance("4020", tenant["id"]) < 0


def test_task_is_idempotent_on_same_day(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()
        loan_id = loan.id

    first = apply_penalties_all_tenants(as_of=date(2026, 1, 31))
    second = apply_penalties_all_tenants(as_of=date(2026, 1, 31))

    assert first["total_posted"] >= 1
    assert second["total_posted"] == 0

    with app.app_context():
        _activate(app, tenant)
        loan = db.session.get(Loan, loan_id)
        assert loan.last_penalty_date == date(2026, 1, 31)
