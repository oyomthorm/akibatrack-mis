"""Integration tests for penalty accrual (ADR-0034).

Structural assertions dominate: overdue_amount is derived from the
fixture's auto-generated schedule, so exact figures would couple this
test to `schedule_service` internals. What matters here is the flow:
overdue → DPD > 0 → in_arrears → month-end accrual → GL → idempotence.

The `make_overdue_loan` adapter is careful about two things:

  1. It pins `disbursed_at` to a fixed past date (2025-11-01), so runs
     at historical `as_of` dates are not skipped by the service's
     `start >= as_of` guard. Without this, `make_disbursed_loan`'s
     default `date.today()` would cause every historical run to no-op.

  2. It backdates every schedule row's `due_date` to 2025-12-01, so
     DPD is deterministic and past-due aging is unambiguous.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.loans.models import Loan, LoanApplication
from app.tenants.loans.services import penalty_service, repayment_service

# ---------------------------------------------------------------------------
# Helpers (same pattern as the accrual integration tests)
# ---------------------------------------------------------------------------


def _activate(app, tenant):
    """Set the tenant context inside an app context (caller owns app_ctx)."""
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def _gl_balance(code: str, tenant_id: int) -> Decimal:
    """DR − CR for a GL code. Positive = net debit."""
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
    """Turn `make_disbursed_loan`'s return value into a Loan model.

    The fixture returns an int (loan_id) in the current code. Accept a
    Loan object too, in case the return type changes; fall back to
    looking up by application_id defensively.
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
            f"make_disbursed_loan returned int {result!r}; could not "
            f"resolve to a Loan by id or application_id."
        )
    raise TypeError(
        f"make_disbursed_loan returned unexpected type " f"{type(result).__name__}: {result!r}"
    )


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def make_overdue_loan(make_disbursed_loan):
    """Adapter over `make_disbursed_loan` for penalty tests.

    Sets up a loan that is entirely overdue as of any test date, with a
    configurable penalty rate, no grace, no cap.
    """

    def _make(
        *,
        principal: Decimal = Decimal("100000"),
        penalty_rate: Decimal = Decimal("2"),
    ) -> Loan:
        loan = _resolve_loan(make_disbursed_loan(principal=principal))

        # Pin an anchor far enough back that any test's `as_of`
        # is after the fallback start (disbursed_at - 1 day).
        loan.disbursed_at = datetime(2025, 11, 1, tzinfo=UTC)
        loan.last_penalty_date = None
        loan.days_past_due = 0
        loan.penalty_rate_per_day = penalty_rate
        loan.grace_days = 0
        loan.penalty_cap_percent = None
        loan.penalty_accrued_unposted = Decimal("0.000000")
        loan.penalty_accrued_total = Decimal("0.00")

        # Backdate every scheduled installment to a fixed past date.
        for inst in loan.schedule:
            inst.due_date = date(2025, 12, 1)

        db.session.flush()
        return loan

    return _make


# ---------------------------------------------------------------------------
# DPD + status transition (ADR-0034 §D1, §D2, §D8)
# ---------------------------------------------------------------------------


def test_dpd_computed_and_status_flips_active_to_in_arrears(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        assert loan.status == "active"
        assert loan.days_past_due == 0

        result = penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()

        db.session.refresh(loan)
        # Jan 15 - Dec 1 = 45 days past due.
        assert loan.days_past_due == 45
        assert loan.status == "in_arrears"
        assert result.dpd_updated == 1


def test_dpd_returns_to_zero_and_status_flips_back_when_caught_up(app, tenant, make_overdue_loan):
    """If the schedule is fully paid, the loan is no longer in arrears."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # First, go into arrears.
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.status == "in_arrears"

        # Simulate the member paying the full overdue schedule.
        for inst in loan.schedule:
            inst.principal_paid = inst.principal_due
            inst.interest_paid = inst.interest_due
            inst.penalty_paid = inst.penalty_due
        db.session.commit()

        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 16))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.days_past_due == 0
        assert loan.status == "active"


# ---------------------------------------------------------------------------
# Month-end accrual + GL (ADR-0034 §D6)
# ---------------------------------------------------------------------------


def test_month_end_posts_accrual(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Run every day of January. Only Jan 31 is month-end, so only
        # one posting fires.
        for day in range(1, 32):
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_penalty > 0
        assert loan.penalty_accrued_total == loan.balance_penalty
        assert loan.penalty_accrued_unposted == Decimal("0.000000")
        assert loan.last_penalty_date == date(2026, 1, 31)

        # GL: DR 1110 (asset positive), CR 4020 (income, negative).
        assert _gl_balance("1110", tenant["id"]) > 0
        assert _gl_balance("4020", tenant["id"]) < 0
        assert _gl_balance("1110", tenant["id"]) == -_gl_balance("4020", tenant["id"])

        # Trial balance stays balanced.
        assert _trial_balanced(tenant["id"])


def test_non_month_end_does_not_post(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Jan 15 is not month-end: accumulator grows, but nothing
        # posts and `balance_penalty` is untouched.
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()

        db.session.refresh(loan)
        assert loan.penalty_accrued_unposted > 0
        assert loan.balance_penalty == Decimal("0.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Idempotence (ADR-0034 §D10)
# ---------------------------------------------------------------------------


def test_re_run_same_day_is_noop(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        first = loan.penalty_accrued_unposted

        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.penalty_accrued_unposted == first


def test_backwards_run_is_noop(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        first = loan.penalty_accrued_unposted

        # Backwards run must be a no-op.
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 5))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.penalty_accrued_unposted == first
        assert loan.last_penalty_date == date(2026, 1, 15)


# ---------------------------------------------------------------------------
# Non-compounding (ADR-0034 §D5)
# ---------------------------------------------------------------------------


def test_penalty_base_excludes_prior_penalty(app, tenant, make_overdue_loan):
    """Two consecutive single-day runs must accrue the same amount.
    Warm-up is required: last_penalty_date starts at disbursed_at - 1,
    so the first run is a catch-up over many days. Only after that do
    subsequent runs accrue one day each.
    """
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan(penalty_rate=Decimal("2"))
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Warm up to Jan 14 so the next two runs are single-day.
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 14))
        db.session.commit()
        db.session.refresh(loan)
        start_accumulator = loan.penalty_accrued_unposted
        assert start_accumulator > 0

        # Day 1 — exactly one day (Jan 15).
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        day1_increment = loan.penalty_accrued_unposted - start_accumulator

        # Day 2 — exactly one day (Jan 16).
        penalty_service.run_penalty_accrual(as_of=date(2026, 1, 16))
        db.session.commit()
        db.session.refresh(loan)
        day2_increment = loan.penalty_accrued_unposted - start_accumulator - day1_increment

        assert day1_increment == day2_increment


# ---------------------------------------------------------------------------
# Grace period (ADR-0034 §D3)
# ---------------------------------------------------------------------------


def test_grace_period_delays_accrual(app, tenant, make_overdue_loan):
    """grace_days=3 → no accrual for DPD 1, 2, 3; accrual starts at DPD 4."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        loan.grace_days = 3
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # DPD=3 on Dec 4 → grace covers it → nothing accrued.
        penalty_service.run_penalty_accrual(as_of=date(2025, 12, 4))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.penalty_accrued_unposted == Decimal("0.000000")

        # DPD=4 on Dec 5 → past grace → accrues one day.
        penalty_service.run_penalty_accrual(as_of=date(2025, 12, 5))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.penalty_accrued_unposted > 0


# ---------------------------------------------------------------------------
# Lifetime cap (ADR-0034 §D7)
# ---------------------------------------------------------------------------


def test_cap_stops_accrual_at_principal_pct(app, tenant, make_overdue_loan):
    """cap=2% of 100,000 = 2,000. Long accrual must not exceed it."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan(penalty_rate=Decimal("2"))
        loan.penalty_cap_percent = Decimal("2")
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Run a full year to overshoot the cap.
        for month in range(1, 13):
            for day in range(1, 29):
                penalty_service.run_penalty_accrual(as_of=date(2026, month, day))
                db.session.commit()

        db.session.refresh(loan)
        # Cap enforced exactly to the cent (round-half-up at posting
        # time allows up to 1¢ overshoot in theory; assert tight here).
        assert loan.penalty_accrued_total <= Decimal("2000.00")
        assert loan.penalty_accrued_total >= Decimal("1999.00")


# ---------------------------------------------------------------------------
# Zero-rate loans accrue nothing but still track DPD
# ---------------------------------------------------------------------------


def test_zero_penalty_rate_loan_no_accrual(app, tenant, make_overdue_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan(penalty_rate=Decimal("0"))
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(1, 32):
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        # No money — zero rate.
        assert loan.balance_penalty == Decimal("0.00")
        assert loan.penalty_accrued_unposted == Decimal("0.000000")
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")
        # But DPD is tracked regardless — arrears is a state, not a fee.
        assert loan.days_past_due == 61  # Jan 31 - Dec 1
        assert loan.status == "in_arrears"


# ---------------------------------------------------------------------------
# Trial balance after accrual + repayment
# ---------------------------------------------------------------------------


def test_penalty_repayment_clears_1110_not_4020(app, tenant, make_overdue_loan):
    """Repayment's CR must land on 1110 (reducing the receivable),
    not on 4020 (which would double-count income — the post-accrual
    cash-basis bug ADR-0037 §D4 was written to prevent).
    """
    with app.app_context():
        _activate(app, tenant)
        loan = make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Accrue through Jan 31 so penalty is posted.
        for day in range(1, 32):
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        penalty_balance = loan.balance_penalty
        assert penalty_balance > 0
        # Only penalty in 1110 at this point (no interest accrual ran).
        assert _gl_balance("1110", tenant["id"]) == penalty_balance
        assert _gl_balance("4020", tenant["id"]) == -penalty_balance

        # Repay exactly the penalty balance.
        repayment_service.post(
            loan,
            amount=penalty_balance,
            posting_date=date.today(),
            actor_id=None,
        )
        db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_penalty == Decimal("0.00")
        # 1110 nets to zero — accrual DR + repayment CR cancel.
        assert _gl_balance("1110", tenant["id"]) == Decimal("0.00")
        # 4020 unchanged by repayment (income already recognized at
        # accrual, not at cash receipt).
        assert _gl_balance("4020", tenant["id"]) == -penalty_balance

        # Trial balance balanced throughout.
        assert _trial_balanced(tenant["id"])


def test_penalty_accrual_keeps_trial_balance_balanced(app, tenant, make_overdue_loan):
    """Multi-month penalty accrual without any repayment: trial
    balance stays balanced after every posting.
    """
    with app.app_context():
        _activate(app, tenant)
        make_overdue_loan()
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        # Two month-ends: Jan 31 and Feb 28.
        for day in range(1, 32):  # Jan
            penalty_service.run_penalty_accrual(as_of=date(2026, 1, day))
            db.session.commit()
            assert _trial_balanced(tenant["id"])

        for day in range(1, 29):  # Feb
            penalty_service.run_penalty_accrual(as_of=date(2026, 2, day))
            db.session.commit()
            assert _trial_balanced(tenant["id"])
