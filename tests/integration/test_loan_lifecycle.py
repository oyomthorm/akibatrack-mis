"""Loan lifecycle invariants (ADR-0037 §D12).

The exit criterion "trial balance balances after every loan
operation" is checked after accrual and after repayment. The Part 6
handoff adds a sharper invariant: the DR 1110 posted by accrual must
be exactly offset by the CR 1110 posted by the repayment's interest
leg, so a fully-repaid loan nets 1110 to zero.

The repayment leg is posted directly (LoanTransaction + GLService)
rather than via `repayment_service`, because we're testing the GL
netting invariant — not Part 5's repayment service, which has its
own tests. The posting shape matches ADR-0037 §D5 exactly:
    DR 1000 Cash    / CR 1110 Interest Receivable (interest leg)
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import Loan, LoanApplication, LoanTransaction
from app.tenants.loans.services.accrual_service import run_accrual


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


def _trial_balanced(tenant_id: int) -> bool:
    dr, cr = (
        db.session.query(
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0),
        )
        .filter(JournalLine.tenant_id == tenant_id)
        .first()
    )
    return Decimal(str(dr)) == Decimal(str(cr))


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
            f"make_disbursed_loan returned int {result!r}; could not "
            f"resolve to a Loan by id or application_id."
        )
    raise TypeError(
        f"make_disbursed_loan returned unexpected type " f"{type(result).__name__}: {result!r}"
    )


@pytest.fixture
def make_test_loan(make_disbursed_loan):
    def _make(
        *,
        principal,
        interest_rate,
        interest_method,
        disbursed_at,
    ):
        loan = _resolve_loan(make_disbursed_loan(principal=principal))
        loan.interest_rate = interest_rate
        loan.interest_method = interest_method
        loan.disbursed_at = disbursed_at
        loan.last_accrued_date = None
        db.session.flush()
        return loan

    return _make


def _post_interest_repayment(loan, amount: Decimal, tenant_id: int) -> None:
    """Test-side mock of Part 5's repayment posting (ADR-0037 §D5).

    Writes a LoanTransaction(kind='repayment') with the interest
    allocation set and posts DR 1000 / CR 1110. This is what Part 5's
    real service does for the interest leg; the mock exists only to
    avoid coupling this test to repayment_service's internal signature.
    """
    loan.balance_interest -= amount
    txn = LoanTransaction(
        tenant_id=tenant_id,
        loan_id=loan.id,
        kind="repayment",
        amount=amount,
        allocated_to_interest=amount,
        posted_at=datetime.now(UTC),
    )
    db.session.add(txn)
    db.session.flush()
    GLService.post(
        source_kind="loans.repayment",
        source_id=txn.id,
        posting_date=date.today(),
        lines=[
            {"code": "1000", "debit": amount},
            {"code": "1110", "credit": amount},
        ],
        tenant_id=tenant_id,
    )


# ---------------------------------------------------------------------------
# Invariant 1 — trial balance stays balanced after accrual
# ---------------------------------------------------------------------------


def test_balanced_after_accrual_only(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="flat",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        assert _trial_balanced(tenant["id"])  # after disbursement

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        assert _trial_balanced(tenant["id"])  # after accrual
        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")


# ---------------------------------------------------------------------------
# Invariant 2 — 1110 nets to zero after a full repayment of accrued interest
# ---------------------------------------------------------------------------


def test_balanced_after_accrual_and_repayment(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Disburse: 1110 untouched.
        assert _trial_balanced(tenant["id"])
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")

        # Accrue through Jan 31.
        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()
        assert _trial_balanced(tenant["id"])
        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")

        db.session.refresh(loan)
        accrued = loan.balance_interest
        assert accrued == Decimal("2000.00")

        # Repay exactly the accrued interest.
        _post_interest_repayment(loan, accrued, tenant["id"])
        db.session.commit()

        # Balanced; 1110 fully offset.
        assert _trial_balanced(tenant["id"])
        assert _gl_balance("1110", tenant["id"]) == Decimal("0.00")
        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("0.00")


def test_balanced_after_two_month_cycles_and_full_repayment(app, tenant, make_test_loan):
    """Two accruals (Jan + Feb) then a single repayment of the total
    nets 1110 to zero and keeps the trial balance balanced."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):  # Jan
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()
        for day in range(1, 29):  # Feb
            run_accrual(as_of=date(2026, 2, day))
            db.session.commit()

        db.session.refresh(loan)
        accrued_total = loan.balance_interest
        assert accrued_total == Decimal("4000.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("4000.00")

        _post_interest_repayment(loan, accrued_total, tenant["id"])
        db.session.commit()

        assert _trial_balanced(tenant["id"])
        assert _gl_balance("1110", tenant["id"]) == Decimal("0.00")


# ---------------------------------------------------------------------------
# Part 7 — penalty accrual + repayment keeps 1110 netting to zero
# ---------------------------------------------------------------------------


def test_balanced_after_penalty_and_repayment(app, tenant, make_test_loan):
    """Accrue interest + penalty, repay both, assert 1110 nets to zero
    and the trial balance is balanced at every step.
    """
    from app.tenants.loans.services import penalty_service

    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="flat",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        # Set penalty fields, backdate the schedule so DPD > 0.
        loan.penalty_rate_per_day = Decimal("1")
        loan.grace_days = 0
        loan.penalty_cap_percent = None
        loan.last_penalty_date = None
        for inst in loan.schedule:
            inst.due_date = date(2025, 12, 1)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Jan: run both engines daily.
        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert _trial_balanced(tenant["id"])

        # 1110 == accrued interest + accrued penalty.
        accrued_interest = loan.balance_interest
        accrued_penalty = loan.balance_penalty
        assert accrued_interest > 0
        assert accrued_penalty > 0
        assert _gl_balance("1110", tenant["id"]) == accrued_interest + accrued_penalty

        # Repay both legs in one payment.
        total_owed = accrued_interest + accrued_penalty
        _post_interest_repayment(loan, total_owed, tenant["id"])
        db.session.commit()

        db.session.refresh(loan)
        assert _trial_balanced(tenant["id"])
        assert _gl_balance("1110", tenant["id"]) == Decimal("0.00")
