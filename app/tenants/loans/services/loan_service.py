"""Loan account lifecycle: create from application, disburse, close, write off.

All money movements post inline via GLService.post() (ADR-0037 §D1).
Every posting is balanced by construction (ADR-0037 §D12).

State machine (ADR-0036 §D4):

    (created) → pending_disbursement → active
                                        ├── in_arrears  (Part 7, DPD ≥ 1)
                                        ├── closed      (Part 5, balance zero)
                                        ├── suspended   (Part 8, forbearance)
                                        └── written_off (this module)

Disbursement is the trigger that (a) generates the schedule,
(b) posts the loan receivable to the GL, and (c) transitions the
parent application to `disbursed` per ADR-0036 §D3.

Part 8 adds `suspend()` / `resume()` (ADR-0036 §D4, §D7, §D10) and
records `status_reason`, `status_reason_code`, and `status_changed_at`
on every manual transition (ADR-0036 §D5, §D11).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import (
    Loan,
    LoanApplication,
    LoanProduct,
    LoanSchedule,
    LoanTransaction,
)
from app.tenants.loans.services import schedule_service

ZERO = Decimal("0.00")
_REPAYABLE_STATUSES = ("active", "in_arrears")
#: ADR-0036 §D4: write-off is allowed from `active`, `in_arrears`,
#: and `suspended` (a suspended loan can still be written off if the
#: board decides to). Distinct from `_REPAYABLE_STATUSES` because
#: repayment is *refused* while suspended (§D10).
_WRITABLE_STATUSES = ("active", "in_arrears", "suspended")


class LoanServiceError(Exception):
    """Raised when a lifecycle operation is illegal for the loan's state."""


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def create_from_application(
    application: LoanApplication,
    *,
    actor_id: int | None = None,
) -> Loan:
    """Create a `pending_disbursement` loan from an approved application.

    Snapshots from the product, as it stands now (ADR-0031 §D6 for
    interest; ADR-0034 §D3/§D6/§D7 for penalty):

      - interest_rate, interest_method, schedule_frequency
      - penalty_rate_per_day, grace_days, penalty_cap_percent

    Subsequent product edits do not affect this loan. Note the
    semantics of `penalty_rate_per_day`: despite the column name it
    holds a MONTHLY percentage (2.000000 = 2%/month), per ADR-0034
    §D4 and per the naming inherited from migration 0029.

    Refuses if the application is not `approved`, or if a loan has
    already been created for this application. The second guard
    covers the window between loan creation and disbursement, when
    the application still reads `approved` — without it, a double-
    click or a retried POST creates a duplicate loan. UNIQUE
    (tenant_id, application_id) on `loans` (migration
    0034_loans_hardening) is the DB-level backstop.
    """
    if application.status != "approved":
        raise LoanServiceError(
            f"application {application.id} is {application.status!r}, not 'approved'"
        )

    existing = db.session.query(Loan).filter(Loan.application_id == application.id).first()
    if existing is not None:
        raise LoanServiceError(f"application {application.id} already has loan {existing.id}")

    product = db.session.get(LoanProduct, application.product_id)
    loan = Loan(
        tenant_id=get_tenant_id(),
        member_id=application.member_id,
        product_id=application.product_id,
        application_id=application.id,
        principal=application.requested_amount,
        interest_rate=product.interest_rate,
        interest_method=product.interest_method,
        schedule_frequency=product.schedule_frequency,
        term_months=application.requested_term_months,
        status="pending_disbursement",
        balance_principal=ZERO,
        balance_interest=ZERO,
        balance_penalty=ZERO,
        balance_credit=ZERO,
        # --- Phase 4 Part 7 — penalty snapshot (ADR-0034 §D3/§D6/§D7) ---
        penalty_rate_per_day=product.penalty_rate_per_day,
        grace_days=product.grace_days or 0,
        penalty_cap_percent=product.penalty_cap_percent,
        # --- end Phase 4 Part 7 ---
    )
    db.session.add(loan)
    db.session.flush()
    return loan


# ---------------------------------------------------------------------------
# Disburse
# ---------------------------------------------------------------------------


def disburse(
    loan: Loan,
    *,
    disbursement_date: date,
    first_due_date: date,
    actor_id: int | None = None,
) -> Loan:
    """Activate the loan, build the schedule, post DR 1100 / CR 1000.

    ADR-0037 §D2. Steps, in order:

      1. Guard: `pending_disbursement`, positive principal.
      2. If the loan has a parent application, re-check that every
         accepted guarantor's active savings still cover their
         pledge. The `LoanGuarantor` model docstring calls this out:
         the pledge is a soft reservation, and a guarantor who has
         withdrawn below their pledge blocks disbursement. This runs
         before any state mutation so a refusal leaves the loan
         untouched.
      3. Transition to `active`; stamp `disbursed_at`, `maturity_date`,
         and `balance_principal`.
      4. Generate and persist the schedule.
      5. Post the disbursement LoanTransaction and the balanced GL
         entry (`DR 1100 / CR 1000`).
      6. Transition the parent application to `disbursed` per
         ADR-0036 §D3.

    No fee is posted at disbursement. Product fees with
    `timing='at_disbursement'` are a separate money movement that
    needs the ADR-0037 fee GL map; deferred to a Part 4a follow-up.
    """
    if loan.status != "pending_disbursement":
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot disburse")
    if loan.principal <= 0:
        raise LoanServiceError("loan principal must be positive")

    # Load and guard the parent application before any state mutation.
    application = (
        db.session.get(LoanApplication, loan.application_id)
        if loan.application_id is not None
        else None
    )
    if application is not None:
        _assert_guarantors_cover(application)

    loan.status = "active"
    loan.disbursed_at = datetime.combine(
        disbursement_date,
        datetime.min.time(),
    ).replace(tzinfo=UTC)
    loan.maturity_date = _maturity(loan, first_due_date)
    loan.balance_principal = loan.principal
    loan.status_changed_at = datetime.now(UTC)

    # Schedule generation (exit criterion invariant lives here).
    installments = schedule_service.build_schedule(
        principal=loan.principal,
        monthly_rate_pct=loan.interest_rate,
        term_months=loan.term_months,
        frequency=loan.schedule_frequency,
        method=loan.interest_method,
        first_due_date=first_due_date,
    )
    for inst in installments:
        db.session.add(
            LoanSchedule(
                tenant_id=get_tenant_id(),
                loan_id=loan.id,
                installment_no=inst.number,
                due_date=inst.due_date,
                principal_due=inst.principal,
                interest_due=inst.interest,
                penalty_due=ZERO,
                principal_paid=ZERO,
                interest_paid=ZERO,
                penalty_paid=ZERO,
                status="pending",
            )
        )

    disburse_at = datetime.combine(disbursement_date, datetime.min.time()).replace(tzinfo=UTC)
    txn = LoanTransaction(
        tenant_id=get_tenant_id(),
        loan_id=loan.id,
        kind="disbursement",
        amount=loan.principal,
        allocated_to_principal=ZERO,
        allocated_to_interest=ZERO,
        allocated_to_penalty=ZERO,
        posted_at=disburse_at,
        posted_by_user_id=actor_id,
    )
    db.session.add(txn)
    db.session.flush()

    GLService.post(
        source_kind="loans.disbursement",
        source_id=txn.id,
        posting_date=disbursement_date,
        lines=[
            {"code": "1100", "debit": loan.principal},
            {"code": "1000", "credit": loan.principal},
        ],
        tenant_id=get_tenant_id(),
    )

    # ADR-0036 §D3 last row — approved → disbursed on disbursement.
    if application is not None:
        application.status = "disbursed"

    return loan


# ---------------------------------------------------------------------------
# Close
# ---------------------------------------------------------------------------


def close(loan: Loan, *, actor_id: int | None = None) -> Loan:
    """Close a fully repaid loan. No journal entry — no money moves."""
    if loan.status not in _REPAYABLE_STATUSES:
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot close")
    if loan.balance_principal or loan.balance_interest or loan.balance_penalty:
        raise LoanServiceError(
            f"loan {loan.id} has outstanding balances: "
            f"principal={loan.balance_principal} "
            f"interest={loan.balance_interest} "
            f"penalty={loan.balance_penalty}"
        )
    loan.status = "closed"
    loan.closed_at = datetime.now(UTC)
    loan.status_changed_at = datetime.now(UTC)
    return loan


# ---------------------------------------------------------------------------
# Write off
# ---------------------------------------------------------------------------


def write_off(
    loan: Loan,
    *,
    reason: str,
    actor_id: int | None = None,
    write_off_date: date | None = None,
) -> Loan:
    """Write off the loan per ADR-0037 §D8. Two entries, one transaction.

    DR 1090 / CR 1100 for principal; DR 5040 / CR 1110 for interest
    and penalty. Both postings share `source_id = txn.id`, so the
    audit trail records them as one event.

    ADR-0036 §D4 allows write-off from `active`, `in_arrears`, or
    `suspended`. ADR-0036 §D7 requires a reason — persisted to
    `status_reason` (free text) and `status_reason_code = "write_off"`.
    """
    if loan.status not in _WRITABLE_STATUSES:
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot write off")
    if not reason:
        raise LoanServiceError("write-off reason is required")

    posting_date = write_off_date or date.today()
    principal_written = loan.balance_principal
    interest_written = loan.balance_interest
    penalty_written = loan.balance_penalty
    total_written = principal_written + interest_written + penalty_written

    if total_written <= 0:
        raise LoanServiceError(f"loan {loan.id} has nothing to write off")

    txn = LoanTransaction(
        tenant_id=get_tenant_id(),
        loan_id=loan.id,
        kind="writeoff",
        amount=total_written,
        allocated_to_principal=principal_written,
        allocated_to_interest=interest_written,
        allocated_to_penalty=penalty_written,
        posted_at=datetime.now(UTC),
        posted_by_user_id=actor_id,
    )
    db.session.add(txn)
    db.session.flush()

    if principal_written > 0:
        GLService.post(
            source_kind="loans.writeoff",
            source_id=txn.id,
            posting_date=posting_date,
            lines=[
                {"code": "1090", "debit": principal_written},
                {"code": "1100", "credit": principal_written},
            ],
            tenant_id=get_tenant_id(),
        )
    if (interest_written + penalty_written) > 0:
        GLService.post(
            source_kind="loans.writeoff",
            source_id=txn.id,
            posting_date=posting_date,
            lines=[
                {"code": "5040", "debit": interest_written + penalty_written},
                {"code": "1110", "credit": interest_written + penalty_written},
            ],
            tenant_id=get_tenant_id(),
        )

    loan.balance_principal = ZERO
    loan.balance_interest = ZERO
    loan.balance_penalty = ZERO
    loan.status = "written_off"
    loan.status_reason = reason
    loan.status_reason_code = "write_off"
    loan.status_changed_at = datetime.now(UTC)
    loan.written_off_at = datetime.now(UTC)
    return loan


# ---------------------------------------------------------------------------
# Suspend / resume (ADR-0036 §D4, §D7, §D10)
# ---------------------------------------------------------------------------


def suspend(
    loan: Loan,
    *,
    reason: str,
    actor_id: int | None = None,
) -> Loan:
    """Freeze a loan (forbearance). ADR-0036 §D10.

    While suspended:
      - Repayments are refused (`assert_repayable` blocks them).
      - Interest does not accrue (`ACCRUING_STATUSES` excludes it).
      - Penalty does not accrue (same filter).
      - Provisioning continues using the DPD frozen here.

    The reason is required (§D7) and persisted to `status_reason`.
    `status_changed_at` becomes the suspension timestamp; `resume()`
    reads it back to compute the DPD freeze duration.
    """
    if loan.status not in _REPAYABLE_STATUSES:
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot suspend")
    if not reason:
        raise LoanServiceError("suspend reason is required")

    now = datetime.now(UTC)
    loan.status = "suspended"
    loan.status_reason = reason
    loan.status_reason_code = "suspend"
    loan.status_changed_at = now
    return loan


def resume(
    loan: Loan,
    *,
    reason: str,
    actor_id: int | None = None,
) -> Loan:
    """Resume a suspended loan. ADR-0036 §D4, §D10.

    Resumes to `in_arrears` if the frozen DPD > 0, else `active`.

    DPD freeze (§D10): the suspension period does not count against
    the member. Implemented by shifting every schedule row's due_date
    forward by the suspension duration, so the next
    `aging.recompute_and_apply` produces the same DPD the loan had at
    suspension. Without the shift, a 60-day suspension would advance
    the DPD by 60, which is exactly what §D10 forbids.

    The reason is required (§D7) and persisted to `status_reason`.
    """
    if loan.status != "suspended":
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot resume")
    if not reason:
        raise LoanServiceError("resume reason is required")

    now = datetime.now(UTC)
    suspended_at = loan.status_changed_at

    # ADR-0036 §D10 — shift the schedule forward by the suspension
    # duration so the loan resumes at the same DPD it was suspended at.
    if suspended_at is not None and loan.schedule:
        suspended_days = max(0, (now - suspended_at).days)
        if suspended_days > 0:
            for inst in loan.schedule:
                inst.due_date = inst.due_date + timedelta(days=suspended_days)

    loan.status = "in_arrears" if (loan.days_past_due or 0) > 0 else "active"
    loan.status_reason = reason
    loan.status_reason_code = "resume"
    loan.status_changed_at = now
    return loan


# ---------------------------------------------------------------------------
# Guard used by Part 5's repayment service, and by Part 4's tests
# ---------------------------------------------------------------------------


def assert_repayable(loan: Loan) -> None:
    """Part 5 calls this before allocating. Part 4's tests call it too.

    Per ADR-0036 §D10, a suspended loan is not repayable — the member
    negotiated a pause. `write_off` uses `_WRITABLE_STATUSES` instead.
    """
    if loan.status not in _REPAYABLE_STATUSES:
        raise LoanServiceError(f"loan {loan.id} is {loan.status!r}, cannot accept repayment")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _maturity(loan: Loan, first_due_date: date) -> date:
    if loan.schedule_frequency == "bullet":
        return first_due_date
    n = schedule_service._num_periods(loan.term_months, loan.schedule_frequency)
    return schedule_service._add_period(first_due_date, loan.schedule_frequency, n - 1)


def _assert_guarantors_cover(application: LoanApplication) -> None:
    """Every accepted guarantor must still have active savings >= pledge.

    Per the `LoanGuarantor` model docstring: the pledge is a soft
    reservation — the amount is recorded but not frozen, so savings
    can be withdrawn until disbursement. This re-check is the last
    line of defence: a guarantor who has withdrawn below their
    pledge blocks disbursement, so the SACCO never lends against
    collateral that is no longer there.

    Runs inside `disburse` before any state mutation. A refusal
    leaves the loan in `pending_disbursement`; the manager can
    address the guarantor's shortfall and retry.
    """
    from sqlalchemy import func

    from app.tenants.savings.models import SavingsAccount

    for g in application.guarantors:
        if g.status != "accepted":
            continue
        total = (
            db.session.query(func.coalesce(func.sum(SavingsAccount.balance), 0))
            .filter(
                SavingsAccount.member_id == g.member_id,
                SavingsAccount.status == "active",
            )
            .scalar()
        )
        available = Decimal(str(total or 0))
        if available < g.pledged_amount:
            raise LoanServiceError(
                f"guarantor member {g.member_id} pledged "
                f"{g.pledged_amount} but has only {available} in "
                f"active savings"
            )
