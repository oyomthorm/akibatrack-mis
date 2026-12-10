"""Income statement service arithmetic and section structure.

Per ADR-0041 §D3 (sections/subtotals) and §D2 (zero-balance accounts
still render).

Tests that read or write the journal must run inside ``tenant_context``,
because RLS resolves tenant scope from the contextvar, not from the
``tenant_id`` argument to individual queries.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.tenancy.context import tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.reports.classification import INCOME_STATEMENT_SECTIONS
from app.tenants.reports.services.income_statement_service import (
    IncomeStatementService,
)
from app.tenants.reports.services.period import ReportPeriod

SEPTEMBER = ReportPeriod(start=date(2025, 9, 1), end=date(2025, 9, 30))


@pytest.fixture
def in_tenant(tenant, app):
    with app.app_context():
        tenant_obj = db.session.get(Tenant, tenant["id"])
        with tenant_context(tenant_obj):
            yield tenant


def _post(tenant, kind, lines, posting_date=date(2025, 9, 15)):
    return GLService.post(
        source_kind=kind,
        source_id=1,
        posting_date=posting_date,
        lines=lines,
        tenant_id=tenant["id"],
    )


def test_empty_period_returns_zero_everywhere(in_tenant):
    statement = IncomeStatementService.compute(SEPTEMBER)
    assert statement.current.net_income == Decimal("0")
    for section in statement.current.sections:
        assert section.subtotal == Decimal("0")
        for line in section.lines:
            assert line.amount == Decimal("0")


def test_income_statement_with_typical_activity(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("150000")},
            {"code": "4000", "credit": Decimal("150000")},
        ],
    )
    _post(
        tenant,
        "savings.interest",
        [
            {"code": "5000", "debit": Decimal("30000")},
            {"code": "2000", "credit": Decimal("30000")},
        ],
    )
    _post(
        tenant,
        "loans.penalty",
        [
            {"code": "1110", "debit": Decimal("3000")},
            {"code": "4020", "credit": Decimal("3000")},
        ],
    )

    statement = IncomeStatementService.compute(SEPTEMBER)
    cur = statement.current

    mfi = cur.sections[0]
    assert mfi.key == "member_finance_income"
    assert mfi.lines[0].code == "4000"
    assert mfi.lines[0].amount == Decimal("150000")
    assert mfi.lines[1].code == "5000"
    assert mfi.lines[1].amount == Decimal("30000")
    assert mfi.subtotal == Decimal("120000")

    oi = cur.sections[1]
    assert oi.key == "other_income"
    assert oi.lines[1].code == "4020"
    assert oi.lines[1].amount == Decimal("3000")
    assert oi.subtotal == Decimal("3000")

    oe = cur.sections[2]
    assert oe.subtotal == Decimal("0")

    assert cur.net_income == Decimal("123000")


def test_net_loss_when_expenses_exceed_income(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("10000")},
            {"code": "4000", "credit": Decimal("10000")},
        ],
    )
    _post(
        tenant,
        "savings.interest",
        [
            {"code": "5000", "debit": Decimal("20000")},
            {"code": "2000", "credit": Decimal("20000")},
        ],
    )

    statement = IncomeStatementService.compute(SEPTEMBER)
    assert statement.current.net_income == Decimal("-10000")


def test_comparative_uses_prior_month(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("100000")},
            {"code": "4000", "credit": Decimal("100000")},
        ],
        posting_date=date(2025, 8, 15),
    )
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("150000")},
            {"code": "4000", "credit": Decimal("150000")},
        ],
        posting_date=date(2025, 9, 15),
    )

    statement = IncomeStatementService.compute(SEPTEMBER)

    assert statement.current.net_income == Decimal("150000")
    assert statement.prior.net_income == Decimal("100000")
    assert statement.prior.period.start == date(2025, 8, 1)
    assert statement.prior.period.end == date(2025, 8, 31)


def test_all_chart_income_expense_codes_have_a_section():
    """Every income/expense code in DEFAULT_GL_ACCOUNTS must be in exactly
    one section. If a new account is added to the chart without a
    section, this test (and the guard in IncomeStatementService) fails.
    """
    from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS

    section_codes = {
        line["code"] for section in INCOME_STATEMENT_SECTIONS for line in section["lines"]
    }
    income_expense_codes = {
        code for code, _, type_ in DEFAULT_GL_ACCOUNTS if type_ in ("income", "expense")
    }
    missing = income_expense_codes - section_codes
    assert not missing, (
        f"Income/expense accounts in the seeded chart with no income "
        f"statement section: {sorted(missing)}. Add them to "
        f"INCOME_STATEMENT_SECTIONS in classification.py."
    )


def test_zero_balance_accounts_still_render():
    """Section line for an account with zero activity still appears —
    no DB access needed, so no tenant context required.
    """
    mfi = INCOME_STATEMENT_SECTIONS[0]
    codes = {line["code"] for line in mfi["lines"]}
    assert codes == {"4000", "5000"}
