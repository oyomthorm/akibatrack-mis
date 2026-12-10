"""Loan collateral service. Phase 10.1 (ADR-0053 D7).

Shared loans-module service closing the SACCO Reg 43 (S.I. 51/2020)
collateral-register gap; inherited unchanged by the moneylender edition.

Lifecycle (implicit states, no status column):

    (created)  ->  held       (attached to application or loan)
    held       ->  released   (loan repaid; security returned)
    held       ->  foreclosed (loan defaulted; SACCO takes possession)

`is_charged` is a denormalised convenience: True when the collateral is
held against a loan (loan_id set AND not released or foreclosed). Kept
in sync by every state transition; the same state can also be computed
inline from the timestamp columns.

All mutating functions commit. Matches user-action service convention
(guarantor_service, application_service, product_service), not the
batch/flush convention of accrual/penalty/repayment services.

Audit emission is automatic via AUDITED_TABLES registration -- the
before_flush listener in app/core/security/audit.py captures every
insert/update/delete on loan_collaterals. No explicit audit calls.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.loans.models import Loan, LoanApplication, LoanCollateral


class CollateralError(Exception):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


# CHECK values from ck_loan_collaterals_kind. Kept in sync with the
# migration; changing either side is a breaking change.
_KIND_VALUES = frozenset(
    {
        "title_deed",
        "vehicle",
        "salary_assignment",
        "guarantor_deed",
        "other",
    }
)

# Reg 39: foreclosed collateral must be disposed within 1 year.
# +365 days (not +1 calendar year): leap-year extension would
# otherwise silently widen the window.
_DISPOSAL_WINDOW_DAYS = 365

# Reg 39's "1 year" deadline is expressed in the SACCO's business
# timezone. Duration-based (+365d) not calendar-based (Reg 39 comment
# above), but the emitted DATE must be Uganda calendar-date so the
# regulator's reading matches the SACCO's wall clock.
_KLA = ZoneInfo("Africa/Kampala")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_id() -> int:
    tid = get_tenant_id()
    if tid is None:
        raise CollateralError(
            "no_tenant_context",
            "Collateral operations require an active tenant context.",
        )
    return int(tid)


def _validate_kind(kind: str) -> str:
    if kind not in _KIND_VALUES:
        raise CollateralError(
            "invalid_kind",
            f"collateral_kind must be one of {sorted(_KIND_VALUES)}; got {kind!r}.",
        )
    return kind


def _validate_attached(c: LoanCollateral) -> None:
    """Assert at least one of loan_application_id, loan_id is set.

    Mirrors ck_loan_collaterals_attached. Guarded at the service layer
    so callers see CollateralError, not IntegrityError at commit time.
    """
    if c.loan_application_id is None and c.loan_id is None:
        raise CollateralError(
            "not_attached",
            "Collateral must attach to a loan_application or a loan.",
        )


def _assert_held(c: LoanCollateral) -> None:
    """Assert the collateral is held (live security) before a transition."""
    if c.released_at is not None:
        raise CollateralError(
            "already_released",
            f"Collateral {c.id} was released at {c.released_at}.",
        )
    if c.foreclosed_at is not None:
        raise CollateralError(
            "already_foreclosed",
            f"Collateral {c.id} was foreclosed at {c.foreclosed_at}.",
        )


# ---------------------------------------------------------------------------
# Creates
# ---------------------------------------------------------------------------


def create_for_application(
    application: LoanApplication,
    *,
    kind: str,
    description: str,
    owner_name: str,
    estimated_value: Decimal | None = None,
    valuation_date: date | None = None,
    registration_number: str | None = None,
    is_insured: bool = False,
    insurance_expiry: date | None = None,
    notes: str | None = None,
    actor_id: int | None = None,
) -> LoanCollateral:
    """Attach a collateral row to a loan application (pre-disbursement).

    Validations:
      - kind is one of the five CHECK-permitted values.
      - Application is in a pre-disbursement state (draft through
        approved) and has no loan yet.
      - description and owner_name are non-empty.

    is_charged is set False -- application-level collateral is a
    pledge, not yet realised. On disbursement, attach_to_loan() flips
    it True and moves the row to loan_id.
    """
    _validate_kind(kind)
    if not description or not description.strip():
        raise CollateralError("missing_description", "Description is required.")
    if not owner_name or not owner_name.strip():
        raise CollateralError("missing_owner", "Owner name is required.")
    if application.status not in ("draft", "submitted", "under_review", "approved"):
        raise CollateralError(
            "application_not_editable",
            f"Application status is {application.status!r}; collateral "
            "can only be added before disbursement.",
        )
    existing_loan = (
        db.session.query(Loan)
        .filter(
            Loan.tenant_id == _tenant_id(),
            Loan.application_id == application.id,
        )
        .first()
    )
    if existing_loan is not None:
        raise CollateralError(
            "application_already_disbursed",
            f"Application {application.id} already has loan "
            f"{existing_loan.id}; use create_for_loan().",
        )

    c = LoanCollateral(
        tenant_id=_tenant_id(),
        loan_application_id=application.id,
        loan_id=None,
        collateral_kind=kind,
        description=description.strip(),
        owner_name=owner_name.strip(),
        estimated_value=estimated_value,
        valuation_date=valuation_date,
        registration_number=registration_number,
        is_charged=False,
        is_insured=is_insured,
        insurance_expiry=insurance_expiry,
        notes=notes,
    )
    db.session.add(c)
    db.session.commit()
    return c


def create_for_loan(
    loan: Loan,
    *,
    kind: str,
    description: str,
    owner_name: str,
    estimated_value: Decimal | None = None,
    valuation_date: date | None = None,
    registration_number: str | None = None,
    is_insured: bool = False,
    insurance_expiry: date | None = None,
    notes: str | None = None,
    actor_id: int | None = None,
) -> LoanCollateral:
    """Attach a collateral row directly to a disbursed loan.

    Use for post-disbursement security (insurance requirements,
    subsequently-acquired collateral). Pre-disbursement collateral
    should be created via create_for_application() then moved with
    attach_to_loan() on disbursement.

    Validations:
      - kind is valid.
      - Loan is not terminal (closed / written_off).
      - description and owner_name are non-empty.

    is_charged is set True immediately: this collateral IS the security
    against the loan.
    """
    _validate_kind(kind)
    if not description or not description.strip():
        raise CollateralError("missing_description", "Description is required.")
    if not owner_name or not owner_name.strip():
        raise CollateralError("missing_owner", "Owner name is required.")
    if loan.status in ("closed", "written_off"):
        raise CollateralError(
            "loan_terminal",
            f"Loan {loan.id} is terminal ({loan.status!r}); " "cannot attach new collateral.",
        )

    c = LoanCollateral(
        tenant_id=_tenant_id(),
        loan_application_id=None,
        loan_id=loan.id,
        collateral_kind=kind,
        description=description.strip(),
        owner_name=owner_name.strip(),
        estimated_value=estimated_value,
        valuation_date=valuation_date,
        registration_number=registration_number,
        is_charged=True,
        is_insured=is_insured,
        insurance_expiry=insurance_expiry,
        notes=notes,
    )
    db.session.add(c)
    db.session.commit()
    return c


# ---------------------------------------------------------------------------
# Lifecycle transitions
# ---------------------------------------------------------------------------


def attach_to_loan(
    collateral: LoanCollateral,
    *,
    loan: Loan,
    actor_id: int | None = None,
) -> LoanCollateral:
    """Move an application-level collateral to the loan on disbursement.

    Transfers loan_application_id -> loan_id, flips is_charged to True.
    The application link is nulled, not preserved -- the historical
    trace lives in the audit log (before/after snapshot). Application-
    level queries see pre-disbursement rows only; loan-level queries
    see post-disbursement rows only.

    Idempotent: if already attached to this loan, no-op. If attached to
    a different loan, raises.
    """
    _assert_held(collateral)
    _validate_attached(collateral)

    if collateral.loan_id == loan.id:
        return collateral

    if collateral.loan_id is not None and collateral.loan_id != loan.id:
        raise CollateralError(
            "already_attached_elsewhere",
            f"Collateral {collateral.id} is already on loan "
            f"{collateral.loan_id}; cannot attach to loan {loan.id}.",
        )

    if loan.status in ("closed", "written_off"):
        raise CollateralError(
            "loan_terminal",
            f"Loan {loan.id} is terminal ({loan.status!r}).",
        )

    collateral.loan_application_id = None
    collateral.loan_id = loan.id
    collateral.is_charged = True
    db.session.commit()
    return collateral


def release(
    collateral: LoanCollateral,
    *,
    actor_id: int | None,
    reason: str | None = None,
) -> LoanCollateral:
    """Release a held collateral (loan repaid; security returned).

    No release_reason column exists; if `reason` is given, appended to
    notes with a timestamp so the audit snapshot captures both the
    state change and the human-readable reason.
    """
    _assert_held(collateral)

    now = datetime.now(UTC)
    collateral.released_at = now
    collateral.released_by_user_id = actor_id
    collateral.is_charged = False
    if reason:
        stamp = f"[{now.strftime('%Y-%m-%d')}] Released by user {actor_id}: {reason}"
        collateral.notes = f"{collateral.notes}\n{stamp}" if collateral.notes else stamp

    db.session.commit()
    return collateral


def mark_foreclosed(
    collateral: LoanCollateral,
    *,
    actor_id: int | None,
    reason: str | None = None,
) -> LoanCollateral:
    """Mark a held collateral as foreclosed (loan defaulted).

    Sets foreclosed_at = now and disposal_deadline = foreclosed_at +
    _DISPOSAL_WINDOW_DAYS (Reg 39: 1-year disposal window).
    is_charged is cleared -- the SACCO has taken possession; the
    collateral is no longer securing a live loan.

    Disposal itself (sale, proceeds, GL posting) is NOT in 10.1 scope.
    Phase 11 adds record_disposal() and the collateral_liquidation
    transaction kind.
    """
    _assert_held(collateral)

    now = datetime.now(UTC)
    collateral.foreclosed_at = now
    # Emit KLA calendar-date (business-local) rather than UTC date.
    # 365-day duration + business-local date presentation. Session-TZ
    # independent: the KLA conversion is explicit.
    collateral.disposal_deadline = (
        now.astimezone(_KLA) + timedelta(days=_DISPOSAL_WINDOW_DAYS)
    ).date()
    collateral.is_charged = False
    if reason:
        stamp = f"[{now.strftime('%Y-%m-%d')}] Foreclosed by user {actor_id}: {reason}"
        collateral.notes = f"{collateral.notes}\n{stamp}" if collateral.notes else stamp

    db.session.commit()
    return collateral


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def coverage_ratio_for_loan(loan_id: int) -> Decimal | None:
    """Return sum(estimated_value) / loan.balance_principal.

    "Held" means released_at IS NULL AND foreclosed_at IS NULL.
    Collateral rows with estimated_value IS NULL are still held (they
    DO secure the loan) but contribute 0 to the numerator.

    Returns:
      - Decimal("0") if no held collateral rows exist (meaningful:
        the loan is uncovered).
      - None if the loan is not found, balance_principal is 0 (fully
        repaid), or held collateral exists but NONE has a value.
      - Decimal ratio to 4 dp otherwise.
    """
    loan = db.session.get(Loan, int(loan_id))
    if loan is None:
        raise CollateralError("loan_not_found", f"Loan {loan_id} not found.")

    balance = Decimal(str(loan.balance_principal or 0))
    if balance <= 0:
        return None

    held = (
        db.session.query(LoanCollateral)
        .filter(
            LoanCollateral.tenant_id == _tenant_id(),
            LoanCollateral.loan_id == loan.id,
            LoanCollateral.released_at.is_(None),
            LoanCollateral.foreclosed_at.is_(None),
        )
        .all()
    )

    if not held:
        return Decimal("0")

    valued = [c.estimated_value for c in held if c.estimated_value is not None]
    if not valued:
        return None

    total = sum((Decimal(str(v)) for v in valued), Decimal("0"))
    return (total / balance).quantize(Decimal("0.0001"))


def list_for_application(application_id: int) -> list[LoanCollateral]:
    return (
        db.session.query(LoanCollateral)
        .filter(
            LoanCollateral.tenant_id == _tenant_id(),
            LoanCollateral.loan_application_id == int(application_id),
        )
        .order_by(LoanCollateral.created_at)
        .all()
    )


def list_for_loan(loan_id: int) -> list[LoanCollateral]:
    return (
        db.session.query(LoanCollateral)
        .filter(
            LoanCollateral.tenant_id == _tenant_id(),
            LoanCollateral.loan_id == int(loan_id),
        )
        .order_by(LoanCollateral.created_at)
        .all()
    )


def get(collateral_id: int) -> LoanCollateral | None:
    return db.session.get(LoanCollateral, int(collateral_id))
