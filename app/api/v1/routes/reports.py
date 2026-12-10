"""Report endpoints for /api/v1 (Phase 8.3 commit 12, ADR-0050 section 4.1).

Endpoints (README section Endpoints L439):
    GET /api/v1/reports/par          portfolio at risk by aging bucket
    GET /api/v1/reports/portfolio    loan portfolio by product + status

These are new aggregations built at the view layer. The existing web
reports (income statement, balance sheet, cash flow) live under
app/tenants/reports/services/ and are NOT exposed via /api/v1 in Phase
8.3 -- README L439 declares only PAR and portfolio. Both endpoints are
read-only; no commit, no lock, no transaction boundary management.

Loan scope: active portfolio = status IN ('active', 'in_arrears').
pending_disbursement is excluded (nothing has been paid out); closed and
written_off are excluded (no longer risk-bearing). Same definition
used by the aging and provision services.

PAR bucket boundaries (aging.aging_bucket, ADR-0035 section D1):
    1: DPD <= 30  (Performing)
    2: DPD <= 90  (Watch)
    3: DPD <= 180 (Substandard)
    4: DPD <= 365 (Doubtful)
    5: DPD > 365  (Loss)

overdue is the sum of aging.compute_overdue_amount per loan. outstanding
is balance_principal + balance_interest + balance_penalty (the money
actually still owed). par_ratio = total_overdue / total_outstanding,
0 when outstanding is zero.

Optional ?as_of=YYYY-MM-DD query parameter; defaults to today. DPD is
computed at as_of, not stored days_past_due, so the report is time
sensitive even on stale data.

Pagination is not applied: both reports aggregate over the tenant's
entire active portfolio. A tenant with millions of loans would need a
streaming or cached variant; out of scope for v1.
"""

from datetime import date, datetime
from decimal import Decimal

from flask import g, jsonify, request
from flask_jwt_extended import jwt_required

from ....tenants.loans.models import Loan, LoanProduct
from ....tenants.loans.services import aging
from ..blueprint import bp
from ..errors import api_error
from ..middleware import api_require_permission

#: Statuses included in the active portfolio for PAR/portfolio reports.
_ACTIVE_STATUSES = ("active", "in_arrears")

_BUCKET_LABELS = {
    "1": "Performing",
    "2": "Watch",
    "3": "Substandard",
    "4": "Doubtful",
    "5": "Loss",
}


def _parse_as_of():
    raw = request.args.get("as_of")
    if not raw:
        return date.today(), None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date(), None
    except ValueError:
        return None, api_error(
            400,
            code="invalid_as_of",
            message="as_of must be YYYY-MM-DD.",
        )


def _active_loans(tenant_id):
    return (
        Loan.query.filter(Loan.tenant_id == tenant_id)
        .filter(Loan.status.in_(_ACTIVE_STATUSES))
        .all()
    )


def _outstanding(loan) -> Decimal:
    return (
        Decimal(loan.balance_principal or 0)
        + Decimal(loan.balance_interest or 0)
        + Decimal(loan.balance_penalty or 0)
    )


# ===========================================================================
# Endpoints
# ===========================================================================


@bp.route("/reports/par", methods=["GET"])
@jwt_required()
@api_require_permission("report.view")
def par_report():
    as_of, err = _parse_as_of()
    if err:
        return err
    tenant_id = int(g.tenant.id)

    buckets = {
        key: {
            "bucket": key,
            "label": label,
            "loan_count": 0,
            "outstanding": Decimal("0.00"),
            "overdue": Decimal("0.00"),
        }
        for key, label in _BUCKET_LABELS.items()
    }

    total_outstanding = Decimal("0.00")
    total_overdue = Decimal("0.00")
    total_loans = 0

    for loan in _active_loans(tenant_id):
        dpd = aging.compute_dpd(loan, as_of=as_of)
        bucket_key = aging.aging_bucket(dpd)
        outstanding = _outstanding(loan)
        overdue = aging.compute_overdue_amount(loan, as_of=as_of) or Decimal("0.00")

        b = buckets[bucket_key]
        b["loan_count"] += 1
        b["outstanding"] += outstanding
        b["overdue"] += overdue

        total_loans += 1
        total_outstanding += outstanding
        total_overdue += overdue

    ordered = [buckets[k] for k in ("1", "2", "3", "4", "5")]
    for b in ordered:
        b["outstanding"] = str(b["outstanding"])
        b["overdue"] = str(b["overdue"])

    ratio = (
        (total_overdue / total_outstanding).quantize(Decimal("0.0001"))
        if total_outstanding > 0
        else Decimal("0.0000")
    )

    return jsonify(
        {
            "as_of": as_of.isoformat(),
            "buckets": ordered,
            "totals": {
                "loan_count": total_loans,
                "outstanding": str(total_outstanding),
                "overdue": str(total_overdue),
                "par_ratio": str(ratio),
            },
        }
    ), 200


@bp.route("/reports/portfolio", methods=["GET"])
@jwt_required()
@api_require_permission("report.view")
def portfolio_report():
    as_of, err = _parse_as_of()
    if err:
        return err
    tenant_id = int(g.tenant.id)

    products = {p.id: p for p in LoanProduct.query.filter(LoanProduct.tenant_id == tenant_id).all()}

    by_product: dict[int, dict] = {}
    total_loans = 0
    total_outstanding = Decimal("0.00")
    total_principal = Decimal("0.00")

    for loan in _active_loans(tenant_id):
        entry = by_product.setdefault(
            loan.product_id,
            {
                "product_id": loan.product_id,
                "product_code": None,
                "product_name": None,
                "loan_count": 0,
                "outstanding": Decimal("0.00"),
                "principal": Decimal("0.00"),
                "status_breakdown": {s: 0 for s in _ACTIVE_STATUSES},
            },
        )
        product = products.get(loan.product_id)
        if product is not None:
            entry["product_code"] = product.code
            entry["product_name"] = product.name

        outstanding = _outstanding(loan)
        principal = Decimal(loan.balance_principal or 0)

        entry["loan_count"] += 1
        entry["outstanding"] += outstanding
        entry["principal"] += principal
        entry["status_breakdown"][loan.status] = entry["status_breakdown"].get(loan.status, 0) + 1

        total_loans += 1
        total_outstanding += outstanding
        total_principal += principal

    items = sorted(by_product.values(), key=lambda e: e["product_id"])
    for entry in items:
        entry["outstanding"] = str(entry["outstanding"])
        entry["principal"] = str(entry["principal"])

    return jsonify(
        {
            "as_of": as_of.isoformat(),
            "by_product": items,
            "totals": {
                "loan_count": total_loans,
                "outstanding": str(total_outstanding),
                "principal": str(total_principal),
            },
        }
    ), 200
