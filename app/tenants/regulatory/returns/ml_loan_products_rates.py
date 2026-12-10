"""Moneylender return -- Loan products and rates declaration (annual).

Specified by ADR-0053 D8:
  - Annual cadence, period end 31 Dec.
  - Body declares active loan products and their rates as of period_end.
  - Source: uploaded `Declaration-form-LOAN-PRODUCTS-AND-RATES.pdf`
    (FIA / moneylender licence renewal forms). No Schedule 4 line
    constraints -- moneylender returns are body-shape simple, unlike
    SACCO UMRA returns.

Purity discipline (mirrors sacco_savings_statement.py):
  - Pure `build_*_body(period_start, period_end, products)` function.
  - All Decimal arithmetic; body emits fixed-point strings only.
  - No datetime.utcnow() (timezone-safe; debt [78]-[81] class).
  - `@register` class delegates to the builder; service layer persists.
"""

from decimal import Decimal

from app.tenants.loans.models import LoanProduct, LoanProductFee

from . import ReturnGenerator, register

_QUANTUM = Decimal("0.01")


def _fmt(v: Decimal) -> str:
    """Format a Decimal as a fixed two-place string for JSONB storage."""
    return f"{Decimal(v).quantize(_QUANTUM)}"


def _fmt_opt(v) -> str | None:
    """Format an optional Decimal. None stays None (not "0.00")."""
    return None if v is None else _fmt(v)


def _product_fees(product_id: int) -> list[dict]:
    """Fetch active fee rows for a product. Query-based, not a
    relationship attribute -- relationship names vary across model
    refactors; the query is stable."""
    fees = (
        LoanProductFee.query.filter(
            LoanProductFee.product_id == product_id,
            LoanProductFee.active.is_(True),
        )
        .order_by(LoanProductFee.code)
        .all()
    )
    return [
        {
            "code": f.code,
            "name": f.name,
            "basis": f.basis,
            "rate": _fmt_opt(f.rate),
            "timing": f.timing,
        }
        for f in fees
    ]


def build_loan_products_rates_body(
    period_start,
    period_end,
    products,
) -> dict:
    """Emit declared products + rates + fees as of period_end.

    Pure function. `products` is an iterable of active LoanProduct rows;
    fee rows are fetched per product via `_product_fees()`. The caller
    is responsible for filtering to active products.
    """
    rows = []
    for p in products:
        rows.append(
            {
                "code": p.code,
                "name": p.name,
                "interest_method": p.interest_method,
                "monthly_rate_pct": _fmt(p.interest_rate),
                "min_amount": _fmt(p.min_amount),
                "max_amount": _fmt(p.max_amount),
                "min_term_months": int(p.min_term_months),
                "max_term_months": int(p.max_term_months),
                "penalty_rate_per_day": _fmt(p.penalty_rate_per_day),
                "schedule_frequency": p.schedule_frequency,
                "fees": _product_fees(p.id),
            }
        )
    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "products": rows,
        "product_count": len(rows),
    }


@register
class MlLoanProductsRatesGenerator(ReturnGenerator):
    """Moneylender annual product-and-rates declaration (ADR-0053 D8).

    Reads active LoanProduct rows for the current tenant and emits the
    declared terms. No state writes; the service layer persists via
    create_draft/regenerate.
    """

    code = "ml.loan_products_rates"

    def generate(self, tenant, period_start, period_end):
        products = (
            LoanProduct.query.filter(LoanProduct.active.is_(True)).order_by(LoanProduct.code).all()
        )
        body = build_loan_products_rates_body(
            period_start,
            period_end,
            products,
        )

        # Sanity: JSONB requires a serializable body.
        import json

        json.dumps(body)

        return body
