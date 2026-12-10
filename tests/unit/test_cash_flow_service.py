"""Cash flow service arithmetic, classification, reconciliation.

Per ADR-0041 §D5 (direct method, classified by source_kind) and §D6
(CASH_FLOW_CATEGORY guard).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.tenancy.context import tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.reports.services.cash_flow_service import CashFlowService
from app.tenants.reports.services.period import ReportPeriod

SEPTEMBER = ReportPeriod(start=date(2025, 9, 1), end=date(2025, 9, 30))
AUGUST_DEPOSIT_DATE = date(2025, 8, 15)
SEPT_DEPOSIT_DATE = date(2025, 9, 15)


@pytest.fixture
def in_tenant(tenant, app):
    with app.app_context():
        tenant_obj = db.session.get(Tenant, tenant["id"])
        with tenant_context(tenant_obj):
            yield tenant


def _post(tenant, kind, lines, posting_date=SEPT_DEPOSIT_DATE):
    return GLService.post(
        source_kind=kind,
        source_id=1,
        posting_date=posting_date,
        lines=lines,
        tenant_id=tenant["id"],
    )


def test_empty_period_reconciles(in_tenant):
    stmt = CashFlowService.compute(SEPTEMBER)
    assert stmt.current.net_change_in_cash == Decimal("0")
    assert stmt.current.beginning_cash == Decimal("0")
    assert stmt.current.ending_cash == Decimal("0")
    # All three sections present, all empty
    assert len(stmt.current.sections) == 3
    for section in stmt.current.sections:
        assert section.lines == ()
        assert section.subtotal == Decimal("0")


def test_single_deposit_appears_in_operating(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2000", "credit": Decimal("10000")},
        ],
    )
    stmt = CashFlowService.compute(SEPTEMBER)
    cur = stmt.current

    # Operating section has the deposit
    operating = cur.sections[0]
    assert operating.key == "operating"
    assert len(operating.lines) == 1
    assert operating.lines[0].source_kind == "savings.deposit"
    assert operating.lines[0].amount == Decimal("10000")
    assert operating.subtotal == Decimal("10000")

    # Investing and financing empty
    assert cur.sections[1].subtotal == Decimal("0")
    assert cur.sections[2].subtotal == Decimal("0")

    # Reconciliation
    assert cur.net_change_in_cash == Decimal("10000")
    assert cur.beginning_cash == Decimal("0")
    assert cur.ending_cash == Decimal("10000")


def test_loan_interest_does_not_touch_cash(in_tenant):
    """loans.interest accrues to 1110 (Interest Receivable), not cash.
    Must not appear in the cash flow statement.
    """
    tenant = in_tenant
    _post(
        tenant,
        "loans.interest",
        [
            {"code": "1110", "debit": Decimal("5000")},
            {"code": "4000", "credit": Decimal("5000")},
        ],
    )
    stmt = CashFlowService.compute(SEPTEMBER)

    # No section has any line
    for section in stmt.current.sections:
        assert section.lines == ()
        assert section.subtotal == Decimal("0")

    # Net change zero — nothing touched cash
    assert stmt.current.net_change_in_cash == Decimal("0")
    assert stmt.current.ending_cash == Decimal("0")


def test_share_dividend_declaration_does_not_touch_cash(in_tenant):
    """shares.dividend (declaration) is DR 3000 / CR 2010 — no cash.
    Must not appear in the cash flow statement.
    """
    tenant = in_tenant
    _post(
        tenant,
        "shares.dividend",
        [
            {"code": "3000", "debit": Decimal("1000")},
            {"code": "2010", "credit": Decimal("1000")},
        ],
    )
    stmt = CashFlowService.compute(SEPTEMBER)
    for section in stmt.current.sections:
        assert section.lines == ()
    assert stmt.current.net_change_in_cash == Decimal("0")


def test_mixed_movements_across_categories(in_tenant):
    tenant = in_tenant
    # Operating inflow: savings deposit
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("100000")},
            {"code": "2000", "credit": Decimal("100000")},
        ],
    )
    # Operating outflow: loan disbursement (cash leaves the SACCO)
    _post(
        tenant,
        "loans.disbursement",
        [
            {"code": "1100", "debit": Decimal("60000")},
            {"code": "1000", "credit": Decimal("60000")},
        ],
    )
    # Financing inflow: share purchase
    _post(
        tenant,
        "shares.purchase",
        [
            {"code": "1000", "debit": Decimal("5000")},
            {"code": "2010", "credit": Decimal("5000")},
        ],
    )
    # Financing outflow: share redemption
    _post(
        tenant,
        "shares.redemption",
        [
            {"code": "2010", "debit": Decimal("1000")},
            {"code": "1000", "credit": Decimal("1000")},
        ],
    )

    stmt = CashFlowService.compute(SEPTEMBER)
    cur = stmt.current

    # Operating: deposit + disbursement = 100,000 - 60,000 = 40,000
    assert cur.sections[0].subtotal == Decimal("40000")
    # Investing: empty
    assert cur.sections[1].subtotal == Decimal("0")
    # Financing: purchase - redemption = 5,000 - 1,000 = 4,000
    assert cur.sections[2].subtotal == Decimal("4000")

    # Net change = 40,000 + 0 + 4,000 = 44,000
    assert cur.net_change_in_cash == Decimal("44000")
    assert cur.beginning_cash == Decimal("0")
    assert cur.ending_cash == Decimal("44000")


def test_reconciliation_holds_across_full_activity(in_tenant):
    """The reconciliation assertion: beginning + net_change == ending.
    Verified explicitly here in addition to the service's internal guard.
    """
    tenant = in_tenant
    # Deposit before the period (in beginning balance)
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("50000")},
            {"code": "2000", "credit": Decimal("50000")},
        ],
        posting_date=AUGUST_DEPOSIT_DATE,
    )
    # Activity during the period
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("30000")},
            {"code": "2000", "credit": Decimal("30000")},
        ],
    )
    _post(
        tenant,
        "loans.disbursement",
        [
            {"code": "1100", "debit": Decimal("20000")},
            {"code": "1000", "credit": Decimal("20000")},
        ],
    )
    _post(
        tenant,
        "shares.purchase",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2010", "credit": Decimal("10000")},
        ],
    )

    stmt = CashFlowService.compute(SEPTEMBER)
    cur = stmt.current

    # Beginning: 50,000 (August deposit)
    assert cur.beginning_cash == Decimal("50000")
    # Net change: +30,000 -20,000 +10,000 = +20,000
    assert cur.net_change_in_cash == Decimal("20000")
    # Ending: 70,000
    assert cur.ending_cash == Decimal("70000")
    # The invariant
    assert cur.beginning_cash + cur.net_change_in_cash == cur.ending_cash


def test_reversal_folds_into_base_kind(in_tenant):
    """A deposit and its reversal cancel to zero on the same line."""
    tenant = in_tenant
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2000", "credit": Decimal("10000")},
        ],
    )
    # Reversal (would normally be created by GLService.reverse)
    _post(
        tenant,
        "savings.deposit.reversal",
        [
            {"code": "2000", "debit": Decimal("10000")},
            {"code": "1000", "credit": Decimal("10000")},
        ],
    )
    stmt = CashFlowService.compute(SEPTEMBER)

    # One line, savings.deposit, net zero
    operating = stmt.current.sections[0]
    assert len(operating.lines) == 1
    assert operating.lines[0].source_kind == "savings.deposit"
    assert operating.lines[0].amount == Decimal("0")
    assert operating.subtotal == Decimal("0")
    assert stmt.current.net_change_in_cash == Decimal("0")


def test_comparative_uses_prior_month(in_tenant):
    tenant = in_tenant
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("10000")},
            {"code": "2000", "credit": Decimal("10000")},
        ],
        posting_date=AUGUST_DEPOSIT_DATE,
    )
    _post(
        tenant,
        "savings.deposit",
        [
            {"code": "1000", "debit": Decimal("30000")},
            {"code": "2000", "credit": Decimal("30000")},
        ],
    )

    stmt = CashFlowService.compute(SEPTEMBER)
    assert stmt.current.net_change_in_cash == Decimal("30000")
    assert stmt.prior.net_change_in_cash == Decimal("10000")
    assert stmt.prior.period.start == date(2025, 8, 1)
    assert stmt.prior.period.end == date(2025, 8, 31)
