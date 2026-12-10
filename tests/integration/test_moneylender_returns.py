"""ADR-0053 D8 -- moneylender returns generator tests.

Covers the 4 ml.* generators added in Phase 10.5a. Each generator is a
pure `build_*_body()` function plus an `@register` class that fetches
input rows. The tests exercise the register class end-to-end through a
provisioned moneylender tenant -- the body shape, the empty-tenant
zeros, and the seeded-product case.

No date-boundary sensitivity: "empty tenant" cases pass an explicit
period window and the tenant has zero journal activity, so
`_period_income` returns Decimal("0") regardless of timezone. The
loan-products case reads active product rows and is period-independent.
The `[78]-[81]` timezone debt does not apply to these tests.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant as _Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _provision(app, edition="moneylender"):
    import uuid

    tag = uuid.uuid4().hex[:8]
    slug = f"mr-{edition[:3]}-{tag}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"ML Returns {tag}",
            edition=edition,
            admin_email=f"admin@{slug}.test",
            admin_password="strong-password-1",
        )
        return {"id": t.id, "slug": t.slug}


def _run_generator(app, tenant_dict, code, period_start, period_end):
    """Call get_generator(code).generate(...) inside tenant context.

    The generator's DB queries filter by tenant_id via RLS +
    tenant_id column, both of which require the contextvars + SET
    LOCAL pair. Same pattern as test_feature_gating.py.
    """
    from app.tenants.regulatory.returns import get_generator

    with app.app_context():
        t = db.session.get(_Tenant, int(tenant_dict["id"]))
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = " f"{int(tenant_dict['id'])}"))
            gen = get_generator(code)
            assert gen is not None, f"no generator registered for {code!r}"
            return gen.generate(t, period_start, period_end)
        finally:
            clear_tenant()


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_registry_has_all_4_moneylender_generators():
    from app.tenants.regulatory.returns import registered_codes

    codes = registered_codes()
    expected = {
        "ml.interest_income",
        "ml.loan_products_rates",
        "ml.portfolio_summary",
        "ml.write_offs",
    }
    missing = expected - set(codes)
    assert not missing, f"missing generators: {missing}"


@pytest.mark.parametrize(
    "code",
    [
        "ml.interest_income",
        "ml.loan_products_rates",
        "ml.portfolio_summary",
        "ml.write_offs",
    ],
)
def test_generator_code_matches_registration(code):
    from app.tenants.regulatory.returns import get_generator

    gen = get_generator(code)
    assert gen is not None, f"no instance for {code!r}"
    assert gen.code == code


# ---------------------------------------------------------------------------
# ml.loan_products_rates
# ---------------------------------------------------------------------------


def test_ml_loan_products_rates_returns_3_seeded_products(app):
    """A freshly provisioned moneylender tenant has 3 ML_* products
    (provisioned by _seed_default_moneylender_products per ADR-0053 D6).
    The generator must reflect all 3, each with its PROC fee."""
    tenant = _provision(app)
    body = _run_generator(
        app,
        tenant,
        "ml.loan_products_rates",
        date(2025, 1, 1),
        date(2025, 12, 31),
    )

    assert body["period_start"] == "2025-01-01"
    assert body["period_end"] == "2025-12-31"
    assert body["product_count"] == 3

    codes = {p["code"] for p in body["products"]}
    assert codes == {"ML_SHORT", "ML_MEDIUM", "ML_SALARY"}

    for p in body["products"]:
        # All products carry the ML shaping per D6.
        assert p["penalty_rate_per_day"] == "0.30"
        assert len(p["fees"]) == 1
        assert p["fees"][0]["code"] == "PROC"
        # Decimal strings, not floats (JSONB safety).
        assert isinstance(p["monthly_rate_pct"], str)
        assert isinstance(p["min_amount"], str)
        assert isinstance(p["max_amount"], str)


# ---------------------------------------------------------------------------
# ml.portfolio_summary
# ---------------------------------------------------------------------------


def test_ml_portfolio_summary_empty_tenant_zeros(app):
    """No loans -> all aggregate figures are "0.00" (not null, not "").
    Empty loan book must not raise ZeroDivisionError in the percentage
    calculations."""
    tenant = _provision(app)
    body = _run_generator(
        app,
        tenant,
        "ml.portfolio_summary",
        date(2025, 1, 1),
        date(2025, 1, 31),
    )

    assert body["gross_loan_book"] == "0.00"
    assert body["active_loans_count"] == 0
    assert body["npl_balance"] == "0.00"
    assert body["npl_pct"] == "0.00"
    assert body["provision_balance"] == "0.00"
    assert body["collateral_value"] == "0.00"
    assert body["collateral_coverage_pct"] == "0.00"


# ---------------------------------------------------------------------------
# ml.interest_income
# ---------------------------------------------------------------------------


def test_ml_interest_income_empty_tenant_zeros(app):
    """No journal activity in the period -> all income figures "0.00"."""
    tenant = _provision(app)
    body = _run_generator(
        app,
        tenant,
        "ml.interest_income",
        date(2025, 1, 1),
        date(2025, 1, 31),
    )

    assert body["period_start"] == "2025-01-01"
    assert body["period_end"] == "2025-01-31"
    assert body["gross_interest_income"] == "0.00"
    assert body["fees_and_charges"] == "0.00"
    assert body["penalty_income"] == "0.00"
    assert body["total_income"] == "0.00"


# ---------------------------------------------------------------------------
# ml.write_offs
# ---------------------------------------------------------------------------


def test_ml_write_offs_empty_tenant_zeros(app):
    """No write-offs, no recoveries -> empty list, zero totals."""
    tenant = _provision(app)
    body = _run_generator(
        app,
        tenant,
        "ml.write_offs",
        date(2025, 1, 1),
        date(2025, 3, 31),
    )

    assert body["period_start"] == "2025-01-01"
    assert body["period_end"] == "2025-03-31"
    assert body["write_offs"] == []
    assert body["write_off_count"] == 0
    assert body["total_written_off"] == "0.00"
    assert body["total_recovered"] == "0.00"
