"""Integration tests for loan interest accrual (ADR-0031 §D7).

`make_test_loan` adapts the Part 5 `make_disbursed_loan` fixture and
overrides rate, method, and disbursed_at afterwards — the underlying
disbursement GL entries are untouched. Accrual only reads
`interest_rate`, `interest_method`, `principal`, `balance_principal`,
and `disbursed_at` from the Loan row.

Two facts about `make_disbursed_loan` that drive the adapter:
  - It drives the UI disbursement flow and returns an **int**
    (the loan_id), not a Loan object.
  - It rejects amounts below the product's min_amount, so tests use
    100,000 UGX (a realistic SACCO loan size).
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.loans.models import Loan, LoanApplication
from app.tenants.loans.services.accrual_service import run_accrual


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


def _resolve_loan(result) -> Loan:
    """Turn `make_disbursed_loan`'s return value into a Loan model.

    The fixture returns an int (loan_id) in the current code. Accept a
    Loan object too, in case the return type changes. Fall back to
    looking up by application_id if the int isn't a loan id — defensive,
    because the fixture's contract isn't documented in the repo.
    """
    if isinstance(result, Loan):
        return result

    if isinstance(result, int):
        loan = db.session.get(Loan, result)
        if loan is not None:
            return loan

        # Fallback: maybe it's an application_id.
        app_row = db.session.get(LoanApplication, result)
        if app_row is not None:
            loan = db.session.query(Loan).filter_by(application_id=app_row.id).first()
            if loan is not None:
                return loan

        raise RuntimeError(
            f"make_disbursed_loan returned int {result!r}; could not "
            f"resolve to a Loan by id or application_id. "
            f"Check app/conftest.py's make_disbursed_loan return value."
        )

    raise TypeError(
        f"make_disbursed_loan returned unexpected type " f"{type(result).__name__}: {result!r}"
    )


@pytest.fixture
def make_test_loan(make_disbursed_loan):
    """Adapter over `make_disbursed_loan` that sets the Part 6 knobs
    after creation and clears `last_accrued_date` so the first
    `run_accrual` anchors at the disbursement date.
    """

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


# ---------------------------------------------------------------------------
# Date-range loop, hand-computed figure
# ---------------------------------------------------------------------------


def test_accrual_loop_declining_equals_monthly_rate(app, tenant, make_test_loan):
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

        # 100,000 × 2% × 1 calendar month = 2,000.00.
        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("2000.00")
        assert loan.interest_accrued_unposted == Decimal("0.000000")
        assert loan.last_accrued_date == date(2026, 1, 31)

        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")
        assert _gl_balance("4000", tenant["id"]) == Decimal("-2000.00")


def test_accrual_loop_flat_uses_original_principal(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="flat",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("2000.00")


# ---------------------------------------------------------------------------
# Idempotence
# ---------------------------------------------------------------------------


def test_re_run_same_date_is_noop(app, tenant, make_test_loan):
    with app.app_context():
        _activate(app, tenant)
        make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        run_accrual(as_of=date(2026, 1, 31))
        db.session.commit()
        first_1110 = _gl_balance("1110", tenant["id"])
        assert first_1110 == Decimal("2000.00")

        run_accrual(as_of=date(2026, 1, 31))
        db.session.commit()
        assert _gl_balance("1110", tenant["id"]) == first_1110


def test_re_run_earlier_date_is_noop(app, tenant, make_test_loan):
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

        run_accrual(as_of=date(2026, 1, 31))
        db.session.commit()
        db.session.refresh(loan)
        first = loan.balance_interest

        run_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)
        assert loan.balance_interest == first
        assert loan.last_accrued_date == date(2026, 1, 31)


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------


def test_dry_run_does_not_persist(app, tenant, make_test_loan):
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
        initial_balance = loan.balance_interest
        initial_last = loan.last_accrued_date

        result = run_accrual(as_of=date(2026, 1, 31), dry_run=True)
        assert result.dry_run is True
        assert result.processed == 1
        assert result.posted == 1
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")
        db.session.refresh(loan)
        assert loan.balance_interest == initial_balance
        assert loan.last_accrued_date == initial_last


# ---------------------------------------------------------------------------
# Month-end gating
# ---------------------------------------------------------------------------


def test_non_month_end_does_not_post(app, tenant, make_test_loan):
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

        run_accrual(as_of=date(2026, 1, 15))
        db.session.commit()
        db.session.refresh(loan)

        assert loan.interest_accrued_unposted > Decimal("0")
        assert loan.balance_interest == Decimal("0.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Day-count edges at month-end
# ---------------------------------------------------------------------------


def test_leap_year_february_posts_full_month(app, tenant, make_test_loan):
    """Feb 2028 has 29 days; both Jan 31 and Feb 29 post 2,000."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2028, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):  # Jan 2 .. Jan 31
            run_accrual(as_of=date(2028, 1, day))
            db.session.commit()
        for day in range(1, 30):  # Feb 1 .. Feb 29
            run_accrual(as_of=date(2028, 2, day))
            db.session.commit()

        db.session.refresh(loan)
        # Two month-end postings: Jan 31 (2,000) + Feb 29 (2,000).
        assert loan.balance_interest == Decimal("4000.00")
        assert loan.last_accrued_date == date(2028, 2, 29)
        assert _gl_balance("1110", tenant["id"]) == Decimal("4000.00")


def test_30_day_month_april_posts_full_month(app, tenant, make_test_loan):
    """Apr 2026 has 30 days; month-end posts 2,000."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 4, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 31):  # Apr 2 .. Apr 30
            run_accrual(as_of=date(2026, 4, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("2000.00")
        assert loan.last_accrued_date == date(2026, 4, 30)
        assert _gl_balance("1110", tenant["id"]) == Decimal("2000.00")


# ---------------------------------------------------------------------------
# Multi-month accumulation
# ---------------------------------------------------------------------------


def test_multi_month_accumulates(app, tenant, make_test_loan):
    """Jan 31 posts 2,000; Feb 28 posts another 2,000; total 4,000."""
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
        assert loan.balance_interest == Decimal("4000.00")
        assert loan.last_accrued_date == date(2026, 2, 28)
        assert _gl_balance("1110", tenant["id"]) == Decimal("4000.00")


# ---------------------------------------------------------------------------
# ADR-0031 §D9 — zero-rate loans
# ---------------------------------------------------------------------------


def test_zero_rate_loan_advances_date_but_posts_nothing(app, tenant, make_test_loan):
    """A zero-rate loan (ADR-0031 §D9) accrues 0 every day and posts
    nothing at month-end. `last_accrued_date` still advances so a
    later rate change (via new loan) doesn't retroactively accrue."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("0"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("0.00")
        assert loan.interest_accrued_unposted == Decimal("0.000000")
        assert loan.last_accrued_date == date(2026, 1, 31)
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Filter behaviors: suspended and zero-balance loans are skipped
# ---------------------------------------------------------------------------


def test_suspended_loan_is_skipped(app, tenant, make_test_loan):
    """`ACCRUING_STATUSES` excludes `suspended`; a suspended loan must
    not accrue and must not touch `last_accrued_date`."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        loan.status = "suspended"
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("0.00")
        assert loan.interest_accrued_unposted == Decimal("0.000000")
        assert loan.last_accrued_date is None
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")


def test_zero_balance_flat_loan_is_skipped(app, tenant, make_test_loan):
    """Flat loans accrue on ORIGINAL principal, so a loan with
    outstanding==0 would still accrue if the service didn't filter
    on `balance_principal > 0`. This test pins that filter: a flat
    loan with balance_principal==0 posts nothing."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="flat",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        loan.balance_principal = Decimal("0")
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(loan)
        assert loan.balance_interest == Decimal("0.00")
        assert _gl_balance("1110", tenant["id"]) == Decimal("0")


# ---------------------------------------------------------------------------
# Two loans in the same tenant accrue independently
# ---------------------------------------------------------------------------


def test_two_loans_accrue_independently(app, tenant, make_test_loan):
    """A flat and a declining loan in the same tenant both accrue
    their own 2,000; 1110 totals 4,000 across both postings."""
    with app.app_context():
        _activate(app, tenant)
        flat = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="flat",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        declining = make_test_loan(
            principal=Decimal("100000"),
            interest_rate=Decimal("2"),
            interest_method="declining_balance",
            disbursed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        for day in range(2, 32):
            run_accrual(as_of=date(2026, 1, day))
            db.session.commit()

        db.session.refresh(flat)
        db.session.refresh(declining)
        assert flat.balance_interest == Decimal("2000.00")
        assert declining.balance_interest == Decimal("2000.00")
        # 1110 sums both DR postings: 2,000 + 2,000.
        assert _gl_balance("1110", tenant["id"]) == Decimal("4000.00")
