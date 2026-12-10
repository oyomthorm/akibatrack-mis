"""UMRA Form 1 -- Risk classification of assets and provisioning.

Specified by:
  - Reg. 45(1): quarterly, due 15th of month after quarter end.
  - Reg. 53(1)(c): quarterly return list.
  - Form 1, Schedule 4, gazette p. 55.
  - Reg. 40(2): classification rules.
  - Reg. 42(1): provisioning percentages.

Classification boundaries (Reg. 40(2)):
  - performing: dpd = 0 (loan current)
  - watch: 1 <= dpd <= 60
  - substandard: 61 <= dpd <= 90
  - doubtful: 91 <= dpd <= 180
  - loss: dpd > 180

The printed form's range labels overlap at boundaries
("one day to sixty days" then "sixty to ninety days" both include
60). This module uses strict boundaries so no loan falls in two
buckets; the choice matches the standard banking reading.

Reg. 40(2) also permits an "installments outstanding" alternate
classifier. This generator uses days-overdue only, consistent with
aging.compute_dpd() (ADR-0034 D1).

Provisioning (Reg. 42(1)):
  performing 1%, watch 5%, substandard 25%, doubtful 50%, loss 100%.
  Applied to outstanding principal per the form's "Outstanding Loan
  Portfolio" column.

Reg. 40(4) reclassification rule (max 2 per loan lifetime, requires
six months or six installments sustained performance) is a
service-layer transition policy, not enforced at report time. Form 1
reports current state; a loan's reclassification history, if needed,
is read from the audit log.

Reg. 41 interest in suspense for substandard/doubtful/loss is
reported on Form 7 line 1.2, not on Form 1. Form 1's required
provision is derived from outstanding principal only.

Suspended loans (ADR-0036 D10): included with their frozen
days_past_due (per ADR-0035, suspended loans continue to be
provisioned). `resume()` shifts schedule rows forward so the next
recompute matches the frozen value; while suspended, the frozen
value on the row is authoritative.

Rescheduled / Regional Loans block: the Loan model has no
is_rescheduled flag today. The block is reported as all-zero with
the same shape as the unrescheduled block. Tracked as ambiguity A12
in docs/regulatory/umra-returns-source.md (added in a follow-up
commit); when the flag lands, the generator gains a filter.

Amounts are emitted as fixed-point decimal strings for JSONB
round-trip safety. All body fields map 1:1 to columns on the
printed Form 1.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.tenants.loans.models import Loan
from app.tenants.loans.services.aging import compute_dpd

from . import ReturnGenerator, register

_TWO_PLACES = Decimal("0.01")

_BUCKET_LABELS = ("performing", "watch", "substandard", "doubtful", "loss")

UMRA_PROVISION_PCT = {
    "performing": Decimal("1.00"),
    "watch": Decimal("5.00"),
    "substandard": Decimal("25.00"),
    "doubtful": Decimal("50.00"),
    "loss": Decimal("100.00"),
}

#: Loan statuses in scope for Form 1. `pending_disbursement` is not
#: yet on the book; `closed` and `written_off` are off the book.
_IN_SCOPE_STATUSES = ("active", "in_arrears", "suspended")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def _umra_classify(dpd: int) -> str:
    """Reg. 40(2) classification from days past due.

    Strict boundaries; dpd<=0 covers the current (performing) case
    and defensive negatives.
    """
    if dpd <= 0:
        return "performing"
    if dpd <= 60:
        return "watch"
    if dpd <= 90:
        return "substandard"
    if dpd <= 180:
        return "doubtful"
    return "loss"


def _dpd_for_loan(loan, as_of: date) -> int:
    """DPD at report time, respecting frozen DPD for suspended loans.

    While suspended, compute_dpd (which reads the schedule) would
    return a growing value because resume() is what shifts the due
    dates forward. The row's persisted `days_past_due` is the frozen
    value and is authoritative.
    """
    if loan.status == "suspended":
        return loan.days_past_due
    return compute_dpd(loan, as_of=as_of)


def _empty_accumulator() -> dict:
    return {
        label: {
            "count": 0,
            "outstanding": Decimal("0"),
            "provision_amount": Decimal("0"),
        }
        for label in _BUCKET_LABELS
    }


def _raw_totals(acc: dict) -> dict:
    return {
        "count": sum(acc[l]["count"] for l in _BUCKET_LABELS),
        "outstanding": sum(
            (acc[l]["outstanding"] for l in _BUCKET_LABELS),
            Decimal("0"),
        ),
        "provision_amount": sum(
            (acc[l]["provision_amount"] for l in _BUCKET_LABELS),
            Decimal("0"),
        ),
    }


def _format_block(acc: dict) -> dict:
    block = {}
    for label in _BUCKET_LABELS:
        entry = acc[label]
        block[label] = {
            "count": entry["count"],
            "outstanding": _fmt(entry["outstanding"]),
            "provision_pct": _fmt(UMRA_PROVISION_PCT[label]),
            "provision_amount": _fmt(entry["provision_amount"]),
        }
    totals = _raw_totals(acc)
    block["subtotal"] = {
        "count": totals["count"],
        "outstanding": _fmt(totals["outstanding"]),
        "provision_amount": _fmt(totals["provision_amount"]),
    }
    return block


def build_risk_classification_body(
    rows: list[tuple[Decimal, int]],
) -> dict:
    """Form 1 body from (outstanding_principal, dpd) tuples.

    Pure function; no DB, no date arithmetic. Each tuple represents
    one loan. Rows with principal <= 0 are skipped (a zero-balance
    loan contributes nothing to a classification total).
    """
    unrescheduled = _empty_accumulator()

    for principal, dpd in rows:
        if principal <= 0:
            continue
        label = _umra_classify(dpd)
        pct = UMRA_PROVISION_PCT[label]
        provision = (principal * pct / Decimal("100")).quantize(
            _TWO_PLACES,
            rounding=ROUND_HALF_UP,
        )
        unrescheduled[label]["count"] += 1
        unrescheduled[label]["outstanding"] += principal
        unrescheduled[label]["provision_amount"] += provision

    # Rescheduled / Regional Loans: no flag on Loan model (A12).
    # Report the block's shape with zeros so a future flag flip
    # is a one-place code change, not a body-shape change.
    rescheduled = _empty_accumulator()

    ur_block = _format_block(unrescheduled)
    res_block = _format_block(rescheduled)

    ur_totals = _raw_totals(unrescheduled)
    res_totals = _raw_totals(rescheduled)
    grand = {
        "count": ur_totals["count"] + res_totals["count"],
        "outstanding": _fmt(ur_totals["outstanding"] + res_totals["outstanding"]),
        "provision_amount": _fmt(ur_totals["provision_amount"] + res_totals["provision_amount"]),
    }

    return {
        "unrescheduled": ur_block,
        "rescheduled": res_block,
        "grand_total": grand,
    }


@register
class SaccoRiskClassificationGenerator(ReturnGenerator):
    """UMRA Form 1 generator (S.I. 51/2020 Reg. 40, 42, 45, Form 1).

    Reads the loan portfolio as of `period_end`, classifies each loan
    per Reg. 40(2), sums by classification, and computes the
    required provision per Reg. 42(1). No state writes.
    """

    code = "sacco.risk_classification"

    def generate(self, tenant, period_start, period_end):
        tenant_id = tenant["id"] if isinstance(tenant, dict) else tenant.id

        loans = (
            db.session.query(Loan)
            .options(selectinload(Loan.schedule))
            .filter(
                Loan.tenant_id == tenant_id,
                Loan.status.in_(_IN_SCOPE_STATUSES),
                Loan.balance_principal > 0,
            )
            .all()
        )

        rows = [
            (
                Decimal(loan.balance_principal),
                _dpd_for_loan(loan, period_end),
            )
            for loan in loans
        ]

        body = build_risk_classification_body(rows)

        # Sanity: JSONB round-trip.
        import json

        json.dumps(body)

        return body
