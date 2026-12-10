"""Integration tests for the loan loss provisioning run (ADR-0035).

Structural assertions — exact figures depend on `make_disbursed_loan`'s
schedule (interest vs principal split), so we anchor on
`required = principal × rate(bucket)` computed from the loan row, not
from the schedule.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.loans.models import Loan, LoanApplication, LoanProvision
from app.tenants.loans.services import provision_service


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


def _allowance(tenant_id: int) -> Decimal:
    """Positive = allowance currently held on 1090 (a credit balance)."""
    return -_gl_balance("1090", tenant_id)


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
        raise RuntimeError(f"make_disbursed_loan returned int {result!r}; unresolved")
    raise TypeError(f"unexpected type {type(result).__name__}")


@pytest.fixture
def make_loan_at_dpd(make_disbursed_loan):
    """Adapter: disbursed loan with a chosen DPD and backdated schedule."""

    def _make(
        *,
        principal: Decimal = Decimal("100000"),
        dpd: int = 0,
        as_of: date = date(2026, 1, 31),
    ) -> Loan:
        loan = _resolve_loan(make_disbursed_loan(principal=principal))
        loan.disbursed_at = datetime(2025, 11, 1, tzinfo=UTC)
        # Set due dates so the oldest unpaid installment lands at
        # (as_of - dpd).
        target_due = date.fromordinal(as_of.toordinal() - dpd)
        for inst in loan.schedule:
            inst.due_date = target_due
        db.session.flush()
        return loan

    return _make


# ---------------------------------------------------------------------------
# Bucket → allowance math, at the integration level
# ---------------------------------------------------------------------------


def test_first_run_posts_required_allowance_for_bucket_1(app, tenant, make_loan_at_dpd):
    with app.app_context():
        _activate(app, tenant)
        make_loan_at_dpd(dpd=10)  # bucket 1, 1%
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        result = provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()

        # 100,000 × 1% = 1,000.
        assert result.total_required == Decimal("1000.00")
        assert result.delta == Decimal("1000.00")
        assert _allowance(tenant["id"]) == Decimal("1000.00")
        assert _trial_balanced(tenant["id"])


def test_first_run_bucket_5_is_full_principal(app, tenant, make_loan_at_dpd):
    with app.app_context():
        _activate(app, tenant)
        make_loan_at_dpd(dpd=400)  # bucket 5, 100%
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        result = provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()

        assert result.total_required == Decimal("100000.00")
        assert _allowance(tenant["id"]) == Decimal("100000.00")


# ---------------------------------------------------------------------------
# Idempotence (§D12)
# ---------------------------------------------------------------------------


def test_second_run_same_date_is_noop(app, tenant, make_loan_at_dpd):
    with app.app_context():
        _activate(app, tenant)
        make_loan_at_dpd(dpd=10)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()
        first_allowance = _allowance(tenant["id"])

        result = provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()

        assert result.delta == Decimal("0")
        assert result.rows_written == 0
        assert _allowance(tenant["id"]) == first_allowance


# ---------------------------------------------------------------------------
# Bucket migration posts a delta
# ---------------------------------------------------------------------------


def test_bucket_downgrade_reverses(app, tenant, make_loan_at_dpd):
    """DPD shrinks between runs (cure): bucket drops, allowance released."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_loan_at_dpd(dpd=40)  # bucket 2, 5%
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()
        assert _allowance(tenant["id"]) == Decimal("5000.00")

        # Simulate a cure: shift due dates so DPD at the next run date
        # (2026-02-28) is 27, landing in bucket 1 (0-30).
        for inst in loan.schedule:
            inst.due_date = date(2026, 2, 1)
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 2, 28))
        db.session.commit()

        # Bucket 1 at 1%: 1,000. Delta from 5,000 → -4,000.
        assert _allowance(tenant["id"]) == Decimal("1000.00")
        assert _trial_balanced(tenant["id"])


def test_bucket_upgrade_increases(app, tenant, make_loan_at_dpd):
    """DPD grows: bucket rises, delta is positive."""
    with app.app_context():
        _activate(app, tenant)
        loan = make_loan_at_dpd(dpd=10)  # bucket 1, 1%
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()
        assert _allowance(tenant["id"]) == Decimal("1000.00")

        # Simulate DPD growth: due dates move into bucket 3 territory.
        for inst in loan.schedule:
            inst.due_date = date(2025, 10, 15)  # ~105 DPD at 2026-01-31
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 2, 28))
        db.session.commit()

        # Bucket 3 at 25%: 25,000. Delta from 1,000 → +24,000.
        assert _allowance(tenant["id"]) == Decimal("25000.00")
        assert _trial_balanced(tenant["id"])


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------


def test_dry_run_does_not_persist(app, tenant, make_loan_at_dpd):
    with app.app_context():
        _activate(app, tenant)
        make_loan_at_dpd(dpd=10)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        result = provision_service.run_provision(as_of=date(2026, 1, 31), dry_run=True)

        assert result.dry_run is True
        assert result.delta == Decimal("1000.00")
        assert result.rows_written == 1
        # Nothing written.
        assert _allowance(tenant["id"]) == Decimal("0")
        assert db.session.query(LoanProvision).filter_by(tenant_id=tenant["id"]).count() == 0


# ---------------------------------------------------------------------------
# Write-off under the allowance
# ---------------------------------------------------------------------------


def test_write_off_uses_allowance(app, tenant, make_loan_at_dpd):
    """Write-off posts DR 1090 / CR 1100 (ADR-0037 §D8). Under-provisioned
    write-off leaves 1090 short; next run tops it up via 5030. Fully
    provisioned write-off nets 1090 back to zero.
    """
    with app.app_context():
        _activate(app, tenant)
        loan = make_loan_at_dpd(dpd=400)  # bucket 5, 100% provisioned
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

        provision_service.run_provision(as_of=date(2026, 1, 31))
        db.session.commit()
        assert _allowance(tenant["id"]) == Decimal("100000.00")

        from app.tenants.loans.services import loan_service

        loan_service.write_off(loan, reason="Member deceased", actor_id=None)
        db.session.commit()

        # Write-off consumed the full allowance (bucket 5 = 100%).
        assert _allowance(tenant["id"]) == Decimal("0.00")
        assert loan.status == "written_off"
        assert loan.status_reason == "Member deceased"
        assert _trial_balanced(tenant["id"])
