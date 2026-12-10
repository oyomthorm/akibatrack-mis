"""Integration tests for ``accrue_interest_all_tenants`` (ADR-0053 D9).

Mirrors ``test_retention_task.py``: the task self-manages tenant
enumeration and per-tenant contexts, so tests call it directly (no
Celery, no http_client). Asserts:
  - The task enumerates active tenants.
  - An eligible active loan in the tenant gets its month-end accrual posted.
  - Re-running the same day is a no-op (GL unchanged, total_posted == 0).
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, inspect

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tasks.interest_tasks import accrue_interest_all_tenants
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.loans.models import Loan, LoanApplication


def _activate(app, tenant):
    """Set the tenant context inside an app context (caller owns app_ctx)."""
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def _gl_balance(code: str, tenant_id: int) -> Decimal:
    """DR minus CR for a GL code. Positive = net debit."""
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
    """Adapter: turn ``make_disbursed_loan`` return (int | Loan |
    LoanApplication) into a Loan model. Same as test_loan_accrual.py.
    """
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
def make_test_loan(make_disbursed_loan):
    """Adapter over ``make_disbursed_loan`` pinning rate/method/disbursed_at
    and clearing ``last_accrued_date`` so the first run anchors at disbursement.
    """

    def _make(
        *,
        principal=Decimal("100000"),
        rate=Decimal("2"),
        disbursed_at=None,
    ):
        loan = _resolve_loan(make_disbursed_loan(principal=principal))
        loan.interest_rate = rate
        loan.interest_method = "declining_balance"
        loan.disbursed_at = disbursed_at or datetime(2026, 1, 1, tzinfo=UTC)
        loan.last_accrued_date = None
        db.session.flush()
        return inspect(loan).identity[0]

    return _make


def test_task_loops_all_tenants(app, tenant):
    result = accrue_interest_all_tenants(as_of=date(2026, 1, 31))
    assert result["tenants_scanned"] >= 1
    assert result["errors"] == []
    assert "total_processed" in result
    assert "total_posted" in result


def test_active_loan_gets_accrual_posted(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan_id = make_test_loan()
        db.session.commit()

    result = accrue_interest_all_tenants(as_of=date(2026, 1, 31))
    assert result["total_processed"] >= 1
    assert result["total_posted"] >= 1

    with app.app_context():
        _activate(app, tenant)
        loan = db.session.get(Loan, loan_id)
        # 100,000 x 2% x 1 month = 2,000.00
        assert loan.balance_interest == Decimal("2000.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")
        assert _gl_balance("4000", tenant["id"]) == Decimal("-2000.00")


def test_task_is_idempotent_on_same_day(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan_id = make_test_loan()
        db.session.commit()

    first = accrue_interest_all_tenants(as_of=date(2026, 1, 31))
    second = accrue_interest_all_tenants(as_of=date(2026, 1, 31))

    assert first["total_posted"] >= 1
    assert second["total_posted"] == 0

    with app.app_context():
        _activate(app, tenant)
        loan = db.session.get(Loan, loan_id)
        assert loan.balance_interest == Decimal("2000.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")
