"""Loan repayment posting (ADR-0033, Phase 4 Part 5; Part 7 additions).

Steps:
  1. Lock the loan row (SELECT ... FOR UPDATE, §D9).
  2. Validate amount > 0 (§D6).
  3. Verify loan is repayable (loan_service.assert_repayable).
  4. Call allocation.allocate() — pure function (§D8).
  5. Update the schedule's paid columns FIFO (§D10).
  6. Reduce loan.balance_* fields; add overpayment to
     balance_credit (§D5).
  7. Create a LoanTransaction row (§D7).
  8. Post the GL entry (§D5 as amended 2026-10-18 and again in
     Part 7: interest + penalty → 1110).
  9. Recompute DPD; may flip in_arrears → active if the member
     caught up (ADR-0034 §D8).
 10. If all repayable balances are zero, close the loan
     (ADR-0036 §D4, ADR-0033 §D5).

Steps 9 and 10 run in that order so a fully-repaid in_arrears loan
reads `in_arrears → active → closed` in the audit trail, which is
the state path an auditor expects to see.

The route commits. This method does not, matching
loan_service.disburse's contract.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import (
    Loan,
    LoanSchedule,
    LoanTransaction,
)
from app.tenants.loans.services import aging, loan_service
from app.tenants.loans.services.allocation import allocate

ZERO = Decimal("0.00")


def post(
    loan: Loan,
    *,
    amount: Decimal,
    posting_date: date,
    actor_id: int | None = None,
) -> Loan:
    """Post a repayment against `loan`. Returns the mutated loan.

    Raises `loan_service.LoanServiceError` on validation failure
    (non-positive amount, non-repayable loan state). The route
    catches it and flashes.
    """
    # 1. Row lock — ADR-0033 §D9. populate_existing forces a fresh
    # read from the DB so two concurrent repayments do not both
    # allocate against a stale balance.
    loan = (
        db.session.query(Loan)
        .filter(Loan.id == loan.id)
        .populate_existing()
        .with_for_update()
        .one()
    )

    # 2. Amount validation — ADR-0033 §D6.
    amount = Decimal(str(amount))
    if amount <= 0:
        raise loan_service.LoanServiceError(f"repayment amount must be positive, got {amount}")

    # 3. Status guard.
    loan_service.assert_repayable(loan)

    # 4. Allocation — ADR-0033 §D1, §D2, §D5, §D8.
    # Priority: penalty → interest → principal → credit. Penalty is
    # paid first, so an in_arrears loan's penalty bucket clears
    # before the aged interest or principal behind it.
    penalty_paid, interest_paid, principal_paid, credit = allocate(
        amount=amount,
        balance_penalty=loan.balance_penalty,
        balance_interest=loan.balance_interest,
        balance_principal=loan.balance_principal,
    )

    # 5. Schedule — ADR-0033 §D10, FIFO within each bucket.
    _update_schedule(loan, penalty_paid, interest_paid, principal_paid)

    # 6. Balances — ADR-0033 §D5.
    loan.balance_penalty -= penalty_paid
    loan.balance_interest -= interest_paid
    loan.balance_principal -= principal_paid
    loan.balance_credit += credit

    # 7. Transaction row — ADR-0033 §D7.
    txn = LoanTransaction(
        tenant_id=get_tenant_id(),
        loan_id=loan.id,
        kind="repayment",
        amount=amount,
        allocated_to_penalty=penalty_paid,
        allocated_to_interest=interest_paid,
        allocated_to_principal=principal_paid,
        posted_at=datetime.combine(posting_date, datetime.min.time()).replace(tzinfo=UTC),
        posted_by_user_id=actor_id,
    )
    db.session.add(txn)
    db.session.flush()

    # 8. GL entry — ADR-0033 §D5 as amended; ADR-0037 §D5.
    _post_gl(
        txn=txn,
        amount=amount,
        penalty_paid=penalty_paid,
        interest_paid=interest_paid,
        principal_paid=principal_paid,
        credit=credit,
        posting_date=posting_date,
    )

    # 9. DPD — ADR-0034 §D8. Runs before close so an in_arrears loan
    # that was fully repaid flips through active before closing.
    # Recompute-and-apply only mutates active ↔ in_arrears; it
    # leaves closed / suspended / written_off alone, so this is a
    # no-op on a loan that has no reason to change state.
    aging.recompute_and_apply(loan)

    # 10. Auto-close — ADR-0036 §D4, ADR-0033 §D5. balance_credit
    # is deliberately excluded: it is a SACCO liability, not a loan
    # obligation.
    if loan.balance_principal == 0 and loan.balance_interest == 0 and loan.balance_penalty == 0:
        loan_service.close(loan, actor_id=actor_id)

    return loan


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------


def _update_schedule(loan, penalty_paid, interest_paid, principal_paid):
    installments = sorted(loan.schedule, key=lambda i: i.installment_no)
    _apply_bucket(installments, "penalty", penalty_paid)
    _apply_bucket(installments, "interest", interest_paid)
    _apply_bucket(installments, "principal", principal_paid)
    for inst in installments:
        inst.status = _derive_status(inst)


def _apply_bucket(installments, bucket: str, amount: Decimal) -> None:
    if amount <= 0:
        return
    due_col = f"{bucket}_due"
    paid_col = f"{bucket}_paid"
    remaining = amount
    for inst in installments:
        if remaining <= 0:
            break
        shortfall = getattr(inst, due_col) - getattr(inst, paid_col)
        if shortfall <= 0:
            continue
        applied = min(remaining, shortfall)
        setattr(inst, paid_col, getattr(inst, paid_col) + applied)
        remaining -= applied


def _derive_status(inst: LoanSchedule) -> str:
    """Derive the installment status from its paid vs. due columns.

    ADR-0033 §D10 permits the four values the DB CHECK allows:
    pending, partial, paid, overdue.
    """
    shortfall = (
        inst.principal_paid < inst.principal_due
        or inst.interest_paid < inst.interest_due
        or inst.penalty_paid < inst.penalty_due
    )
    if not shortfall:
        return "paid"
    today = datetime.now(UTC).date()
    if inst.due_date < today:
        return "overdue"
    any_paid = inst.principal_paid > 0 or inst.interest_paid > 0 or inst.penalty_paid > 0
    if any_paid:
        return "partial"
    return "pending"


# ---------------------------------------------------------------------------
# GL
# ---------------------------------------------------------------------------


def _post_gl(txn, amount, penalty_paid, interest_paid, principal_paid, credit, posting_date):
    """Post the balanced repayment entry (ADR-0033 §D5, ADR-0037 §D5).

    Four-line structure; zero-amount lines omitted:
        DR 1000 Cash on Hand                    (amount received)
        CR 1100 Loans Receivable                (principal portion)
        CR 1110 Interest Receivable             (interest + penalty;
                                                 ADR-0037 §D5: both are
                                                 receivables that net
                                                 to zero on repayment,
                                                 so they share the
                                                 credit leg. This is
                                                 the same net-to-zero
                                                 invariant as Part 6's
                                                 CR 1110 for accrued
                                                 interest.)
        CR 2050 Member Loan Credits             (overpayment)

    The CR for penalty moved from `4020 Penalty Income` (cash basis)
    to `1110 Interest Receivable` in Part 7, because the penalty
    accrual engine now posts `DR 1110 / CR 4020` monthly (ADR-0037
    §D4). Income is recognized when the penalty is *earned* (accrued),
    not when it is *paid*; the repayment therefore clears the
    receivable rather than hitting income a second time. A penalty
    repayment that credited 4020 would double-count the income and
    leave 1110 permanently debited.
    """
    lines = [{"code": "1000", "debit": amount}]
    if principal_paid > 0:
        lines.append({"code": "1100", "credit": principal_paid})
    interest_and_penalty = interest_paid + penalty_paid
    if interest_and_penalty > 0:
        lines.append({"code": "1110", "credit": interest_and_penalty})
    if credit > 0:
        lines.append({"code": "2050", "credit": credit})

    GLService.post(
        source_kind="loans.repayment",
        source_id=txn.id,
        posting_date=posting_date,
        lines=lines,
        tenant_id=get_tenant_id(),
    )
