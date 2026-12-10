"""Balance sheet service arithmetic and section structure.

Per ADR-0041 §D4 (sections/subtotals) and §D2 (zero-balance accounts
still render).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.tenancy.context import tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.reports.services.balance_sheet_service import (
    BalanceSheetService,
)
from app.tenants.reports.services.period import prior_fiscal_year_end

TODAY = date(2026, 10, 19)
PRIOR_FYE = prior_fiscal_year_end(TODAY, 1)  # = date(2025, 12, 31)


@pytest.fixture
def in_tenant(tenant, app):
    with app.app_context():
        tenant_obj = db.session.get(Tenant, tenant["id"])
        with tenant_context(tenant_obj):
            yield tenant


def _post(tenant, kind, lines, posting_date=TODAY):
    return GLService.post(
        source_kind=kind,
        source_id=1,
        posting_date=posting_date,
        lines=lines,
        tenant_id=tenant["id"],
    )


def test_empty_tenant_balances(in_tenant):
    bs = BalanceSheetService.compute(as_of=TODAY)
    assert bs.current.total_assets == Decimal("0")
    assert bs.current.total_liabilities == Decimal("0")
    assert bs.current.total_equity == Decimal("0")
    assert bs.current.total_assets == bs.current.total_liabilities_and_equity


def test_after_savings_deposit(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2000", "credit": Decimal("10000")},
        ],
    )
    bs = BalanceSheetService.compute(as_of=TODAY)
    # Assets: cash 10,000. Liabilities: savings 10,000.
    assert bs.current.total_assets == Decimal("10000")
    assert bs.current.total_liabilities == Decimal("10000")
    assert bs.current.total_equity == Decimal("0")
    assert bs.current.total_assets == bs.current.total_liabilities_and_equity


def test_after_loan_disbursement_and_interest(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "loans.disbursement",
        [
            {"code": "1100", "debit": Decimal("50000")},
            {"code": "1000", "credit": Decimal("50000")},
        ],
    )
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("5000")},
            {"code": "4000", "credit": Decimal("5000")},
        ],
    )
    bs = BalanceSheetService.compute(as_of=TODAY)
    # Assets: 1000 = -50,000 (overdrawn) + 1100 = 50,000 + 1110 = 5,000
    #        => 5,000 total assets. But wait: 1000 has -50,000 which is
    #        negative cash. Sum = -50,000 + 50,000 + 5,000 = 5,000.
    # Liabilities + Equity: 0 + all-time IS = 5,000 (income 4000).
    assert bs.current.total_assets == Decimal("5000")
    assert bs.current.total_liabilities_and_equity == Decimal("5000")


def test_after_provision(in_tenant):
    """Provision DR 5030 / CR 1090 does not change total assets — it
    reduces 1100's contribution via 1090. It reduces equity by the
    provision expense (all-time IS gains -1,000 from 5030)."""
    tenant = in_tenant
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2000", "credit": Decimal("10000")},
        ],
    )
    _post(
        tenant,
        "loans.disbursement",
        [
            {"code": "1100", "debit": Decimal("8000")},
            {"code": "1000", "credit": Decimal("8000")},
        ],
    )
    _post(
        tenant,
        "loans.provision",
        [
            {"code": "5030", "debit": Decimal("1000")},
            {"code": "1090", "credit": Decimal("1000")},
        ],
    )
    bs = BalanceSheetService.compute(as_of=TODAY)
    # Assets: 1000 = 2,000 + 1100 = 8,000 + 1090 = -1,000 = 9,000
    # Liabilities: 2000 = 10,000
    # Equity: -1,000 (net loss from provision expense)
    # 9,000 = 10,000 + (-1,000) ✓
    assert bs.current.total_assets == Decimal("9000")
    assert bs.current.total_liabilities == Decimal("10000")
    assert bs.current.total_equity == Decimal("-1000")
    assert bs.current.total_assets == bs.current.total_liabilities_and_equity


def test_prior_column_is_prior_fiscal_year_end(in_tenant):
    bs = BalanceSheetService.compute(as_of=TODAY)
    assert bs.prior.as_of == PRIOR_FYE
    assert bs.prior.as_of == date(2025, 12, 31)


def test_comparative_respects_fiscal_year_start_month(in_tenant):
    """July-June fiscal year: as-of 2026-10-19 falls in FY 2026-27,
    so prior fiscal year end is 2026-06-30 (last day of FY 2025-26).
    """
    bs = BalanceSheetService.compute(
        as_of=TODAY,
        fiscal_year_start_month=7,
    )
    assert bs.prior.as_of == date(2026, 6, 30)
