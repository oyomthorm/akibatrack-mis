"""Loan loss provisioning (ADR-0035).

Compute the required allowance from aging buckets, diff against the
current `1090 Allowance for Loan Losses` GL balance, and post a
single aggregate delta entry per run (ADR-0037 §D7 / §Alt F).

Per ADR-0035:
  - §D1/§D2: base is outstanding principal, rate per aging bucket.
  - §D3: DPD is computed as of the run date.
  - §D4: reads `1090` GL directly; posts only the delta.
  - §D5: `1090` is cumulative; balance is the allowance.
  - §D7: write-off uses `1090`; if under-provisioned, the run tops
    it up automatically because it reads `1090` directly.
  - §D10/§D12: idempotent within a run date.

Suspended loans (ADR-0036 §D10): provisioning continues using the
DPD frozen at suspension. The loan's `days_past_due` on the row is
whatever was persisted when `loan_service.suspend()` last ran.

Sources of the rates (§D11):
  TenantConfig.settings.loan_provision_rates if present,
  else DEFAULT_RATES (UMRA-typical). Loaded defensively — if the
  tenant config model shape surprises us, we fall back to defaults
  rather than crash the month-end job.

Account codes (ADR-0037 §D7):
  Provision increase: DR 5030 Loan Loss Provision / CR 1090
  Provision decrease: DR 1090 / CR 5030

source_kind = "loans.provision", source_id = first row's id in this
run. The GL entry aggregates across all rows (ADR-0037 §Alt F).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import GLAccount, JournalLine
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import Loan, LoanProvision
from app.tenants.loans.services import aging

TWO = Decimal("0.01")
ZERO = Decimal("0.00")


#: ADR-0035 §D1 default rates per bucket. Overridable per tenant
#: via TenantConfig.settings.loan_provision_rates (§D11).
DEFAULT_RATES: dict[str, Decimal] = {
    "1": Decimal("0.01"),
    "2": Decimal("0.05"),
    "3": Decimal("0.25"),
    "4": Decimal("0.50"),
    "5": Decimal("1.00"),
}

#: Statuses that still participate in provisioning. Per ADR-0036 §D10
#: a suspended loan keeps being bucketed on its frozen DPD.
_PROVISIONED_STATUSES = ("active", "in_arrears", "suspended")


@dataclass
class ProvisionResult:
    run_date: date
    total_required: Decimal = ZERO
    current_allowance: Decimal = ZERO
    delta: Decimal = ZERO
    loans_considered: int = 0
    rows_written: int = 0
    dry_run: bool = False
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def compute_required(*, principal: Decimal, bucket: str, rates: dict[str, Decimal]) -> Decimal:
    """Required allowance for one loan (ADR-0035 §D2). Principal only.

    Rounded half-up to the cent. `principal` is the outstanding
    principal at the run date, not the original disbursed amount.
    """
    if principal <= 0:
        return ZERO
    rate = rates.get(bucket)
    if rate is None:
        raise ValueError(f"no provision rate for bucket {bucket!r}")
    return (Decimal(str(principal)) * Decimal(str(rate))).quantize(TWO, rounding=ROUND_HALF_UP)


def _load_rates(tenant_id: int) -> dict[str, Decimal]:
    """Load per-tenant provision rates, or DEFAULT_RATES if absent.

    ADR-0035 §D11: source is TenantConfig.settings.loan_provision_rates.
    Defensive — any failure loading the config falls back to defaults
    rather than aborting the month-end run.
    """
    try:
        from app.platform.tenants.models import TenantConfig

        cfg = db.session.query(TenantConfig).filter_by(tenant_id=tenant_id).first()
    except Exception:
        return dict(DEFAULT_RATES)

    if cfg is None:
        return dict(DEFAULT_RATES)

    settings = getattr(cfg, "settings", None)
    if not isinstance(settings, dict):
        return dict(DEFAULT_RATES)

    overrides = settings.get("loan_provision_rates")
    if not overrides:
        return dict(DEFAULT_RATES)

    try:
        return {str(k): Decimal(str(v)) for k, v in overrides.items()}
    except Exception:
        return dict(DEFAULT_RATES)


def _current_allowance_balance(tenant_id: int) -> Decimal:
    """Net credit balance on `1090` (allowance is a contra-asset)."""
    gl = db.session.query(GLAccount).filter_by(tenant_id=tenant_id, code="1090").first()
    if gl is None:
        return ZERO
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
    # Allowance builds via CR. Positive means "this much is set aside".
    return Decimal(str(cr)) - Decimal(str(dr))


def _prior_required_for_loan(tenant_id: int, loan_id: int, as_of: date) -> Decimal:
    """The loan's most recent required_amount on or before `as_of`.

    Includes rows on `as_of` itself so a re-run of the same date sees
    delta 0 (ADR-0035 §D12). If no row exists, this is the loan's
    first provision → previous is 0.
    """
    row = (
        db.session.query(LoanProvision)
        .filter(
            LoanProvision.tenant_id == tenant_id,
            LoanProvision.loan_id == loan_id,
            LoanProvision.run_date <= as_of,
        )
        .order_by(
            LoanProvision.run_date.desc(),
            LoanProvision.id.desc(),
        )
        .first()
    )
    return row.required_amount if row is not None else ZERO


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def run_provision(*, as_of: date, dry_run: bool = False) -> ProvisionResult:
    """Compute the required allowance for the tenant and post the delta.

    Steps (ADR-0035 §D4):
      1. For each loan in `active/in_arrears/suspended` with
         principal > 0:
         - recompute DPD (except suspended — use the frozen value)
         - bucket, compute required, look up previous from
           loan_provisions history
         - if delta != 0, queue a row (§D12)
      2. Sum required across all loans.
      3. Read current `1090` balance.
      4. delta_GL = total_required - current_allowance.
      5. If delta_GL != 0, post the aggregate GL entry:
         - increase: DR 5030 / CR 1090
         - decrease: DR 1090 / CR 5030
         - source_kind='loans.provision',
           source_id = first row's id.

    The caller commits. `dry_run` computes the same numbers without
    writing rows or posting.
    """
    tenant_id = get_tenant_id()
    rates = _load_rates(tenant_id)
    result = ProvisionResult(run_date=as_of, dry_run=dry_run)

    loans = db.session.scalars(
        select(Loan).where(
            Loan.tenant_id == tenant_id,
            Loan.status.in_(_PROVISIONED_STATUSES),
            Loan.balance_principal > 0,
        )
    ).all()

    queued: list[LoanProvision] = []
    total_required = ZERO

    for loan in loans:
        # ADR-0036 §D10: a suspended loan's DPD is frozen.
        if loan.status != "suspended":
            aging.recompute_and_apply(loan, as_of=as_of)

        bucket = aging.aging_bucket(loan.days_past_due)
        required = compute_required(
            principal=Decimal(str(loan.balance_principal)),
            bucket=bucket,
            rates=rates,
        )
        total_required += required
        result.loans_considered += 1

        previous = _prior_required_for_loan(tenant_id, loan.id, as_of)
        delta = required - previous
        if delta == 0:
            continue

        row = LoanProvision(
            tenant_id=tenant_id,
            loan_id=loan.id,
            run_date=as_of,
            bucket=bucket,
            days_past_due=loan.days_past_due,
            outstanding_principal=Decimal(str(loan.balance_principal)),
            required_amount=required,
            previous_amount=previous,
            delta=delta,
        )
        queued.append(row)

    result.total_required = total_required
    result.current_allowance = _current_allowance_balance(tenant_id)
    result.delta = total_required - result.current_allowance

    if dry_run:
        result.rows_written = len(queued)
        return result

    if not queued and result.delta == 0:
        return result

    for row in queued:
        db.session.add(row)
    db.session.flush()
    result.rows_written = len(queued)

    if result.delta != 0 and queued:
        source_id = queued[0].id
        if result.delta > 0:
            lines = [
                {"code": "5030", "debit": result.delta},
                {"code": "1090", "credit": result.delta},
            ]
        else:
            amount = -result.delta
            lines = [
                {"code": "1090", "debit": amount},
                {"code": "5030", "credit": amount},
            ]
        GLService.post(
            source_kind="loans.provision",
            source_id=source_id,
            posting_date=as_of,
            lines=lines,
            tenant_id=tenant_id,
        )

    return result
