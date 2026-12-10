"""Aging computation (ADR-0034 §D1, §D2, §D8, §D12).

DPD = days past due on the oldest unpaid installment. Recomputed on
every service that can change the schedule; cached on
`loans.days_past_due` for reporting.

Status flip: `active <-> in_arrears` per ADR-0034 §D2, driven by DPD.

`aging_bucket` is exported for ADR-0035 provisioning (§D12). Bucket
boundaries are provisional until ADR-0035 §D3 pins them.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.tenants.loans.models import Loan

ZERO = Decimal("0.00")


def _oldest_unpaid_due(loan: Loan) -> date | None:
    """Earliest due_date among installments with any outstanding shortfall."""
    oldest: date | None = None
    for inst in loan.schedule:
        has_shortfall = (
            inst.principal_paid < inst.principal_due
            or inst.interest_paid < inst.interest_due
            or inst.penalty_paid < inst.penalty_due
        )
        if not has_shortfall:
            continue
        if oldest is None or inst.due_date < oldest:
            oldest = inst.due_date
    return oldest


def compute_dpd(loan: Loan, as_of: date | None = None) -> int:
    """Days past due (ADR-0034 §D1). 0 means the loan is current."""
    if as_of is None:
        as_of = datetime.now(UTC).date()
    oldest = _oldest_unpaid_due(loan)
    if oldest is None:
        return 0
    return max(0, (as_of - oldest).days)


def compute_overdue_amount(loan: Loan, as_of: date | None = None) -> Decimal:
    """Sum of overdue principal + overdue interest (ADR-0034 §D4, §D5).

    Past-due installments only; excludes penalty from the base — this
    is what makes penalties non-compounding (§D5). If as_of is today,
    installments due today are NOT counted (ADR-0034 §D3: overdue the
    day *after* due date).
    """
    if as_of is None:
        as_of = datetime.now(UTC).date()
    total = Decimal("0")
    for inst in loan.schedule:
        if inst.due_date >= as_of:
            continue
        total += max(ZERO, inst.principal_due - inst.principal_paid)
        total += max(ZERO, inst.interest_due - inst.interest_paid)
    return total


def aging_bucket(dpd: int) -> str:
    """ADR-0035 §D1 bucket label.

    Bucket '1'..'5' (Performing / Watch / Substandard / Doubtful /
    Loss). Boundaries fixed by ADR-0035 §D1. Rates live in
    `provision_service.DEFAULT_RATES` (or the tenant override in
    TenantConfig.settings.loan_provision_rates).
    """
    if dpd <= 30:
        return "1"
    if dpd <= 90:
        return "2"
    if dpd <= 180:
        return "3"
    if dpd <= 365:
        return "4"
    return "5"


def recompute_and_apply(loan: Loan, as_of: date | None = None) -> int:
    """Update loan.days_past_due and loan.status per ADR-0034 §D2, §D8.

    Only `active <-> in_arrears` flips here. `suspended`, `closed`,
    `written_off`, `pending_disbursement` are left alone — their
    transitions belong to other services.
    """
    dpd = compute_dpd(loan, as_of=as_of)
    loan.days_past_due = dpd

    if dpd > 0 and loan.status == "active":
        loan.status = "in_arrears"
    elif dpd == 0 and loan.status == "in_arrears":
        loan.status = "active"

    return dpd
