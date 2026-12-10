"""The Part 1 exit criterion: the balance sheet balances after every
money movement.

Mirrors test_balanced_after_every_operation (savings, Phase 3) and
test_balanced_after_every_loan_operation (loans, Phase 4). Where those
tests assert the trial balance is zero, this one asserts the balance
sheet's accounting equation holds: total_assets == total_liabilities +
total_equity. Both are rearrangements of the same trial balance, but
the balance sheet version is the concrete assertion an auditor reads.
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

TODAY = date(2026, 10, 19)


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


def _assert_balanced(bs, label):
    assert bs.current.total_assets == bs.current.total_liabilities_and_equity, (
        f"Unbalanced after {label}: "
        f"Assets={bs.current.total_assets}, "
        f"Liabilities={bs.current.total_liabilities}, "
        f"Equity={bs.current.total_equity}"
    )


def test_balance_sheet_balances_after_every_operation(in_tenant):
    """The exit criterion. Post each money-movement shape and assert
    the balance sheet's accounting equation after each.
    """
    tenant = in_tenant

    # Each tuple: (source_kind, lines, label)
    # The battery covers every account type that appears on a balance
    # sheet and every direction of movement on those accounts.
    movements = [
        (
            "savings.deposit",
            [
                {"code": "1000", "debit": Decimal("100000")},
                {"code": "2000", "credit": Decimal("100000")},
            ],
            "savings deposit",
        ),
        (
            "savings.withdrawal",
            [
                {"code": "2000", "debit": Decimal("20000")},
                {"code": "1000", "credit": Decimal("20000")},
            ],
            "savings withdrawal",
        ),
        (
            "savings.interest",
            [
                {"code": "5000", "debit": Decimal("1000")},
                {"code": "2000", "credit": Decimal("1000")},
            ],
            "savings interest accrued",
        ),
        (
            "shares.purchase",
            [
                {"code": "1000", "debit": Decimal("5000")},
                {"code": "2010", "credit": Decimal("5000")},
            ],
            "shares purchase",
        ),
        (
            "loans.disbursement",
            [
                {"code": "1100", "debit": Decimal("50000")},
                {"code": "1000", "credit": Decimal("50000")},
            ],
            "loan disbursement",
        ),
        (
            "loans.interest",
            [
                {"code": "1110", "debit": Decimal("5000")},
                {"code": "4000", "credit": Decimal("5000")},
            ],
            "loan interest accrual",
        ),
        (
            "loans.repayment",
            [
                {"code": "1000", "debit": Decimal("10000")},
                {"code": "1110", "credit": Decimal("3000")},
                {"code": "1100", "credit": Decimal("7000")},
            ],
            "loan repayment",
        ),
        (
            "loans.provision",
            [
                {"code": "5030", "debit": Decimal("1000")},
                {"code": "1090", "credit": Decimal("1000")},
            ],
            "loan provision",
        ),
        (
            "loans.writeoff",
            [
                {"code": "1090", "debit": Decimal("1000")},
                {"code": "1100", "credit": Decimal("1000")},
            ],
            "loan writeoff (principal portion)",
        ),
        (
            "shares.dividend",
            [
                {"code": "3000", "debit": Decimal("500")},
                {"code": "2010", "credit": Decimal("500")},
            ],
            "dividend declared",
        ),
        (
            "cash.session.close.variance.short",
            [
                {"code": "5050", "debit": Decimal("50")},
                {"code": "1000", "credit": Decimal("50")},
            ],
            "cash short variance",
        ),
        (
            "cash.session.close.variance.over",
            [
                {"code": "1000", "debit": Decimal("20")},
                {"code": "4030", "credit": Decimal("20")},
            ],
            "cash over variance",
        ),
    ]

    for source_kind, lines, label in movements:
        _post(tenant, source_kind, lines)
        bs = BalanceSheetService.compute(as_of=TODAY)
        _assert_balanced(bs, label)


def test_balance_sheet_balances_with_multiple_entries_in_one_day(in_tenant):
    """Several movements on the same as-of date — the balance sheet
    sums across all of them correctly.
    """
    tenant = in_tenant

    # Post several savings deposits
    for _ in range(5):
        _post(
            tenant,
            "savings.deposit",
            [
                {"code": "1000", "debit": Decimal("1000")},
                {"code": "2000", "credit": Decimal("1000")},
            ],
        )

    # Post a mix of other types
    _post(
        tenant,
        "loans.disbursement",
        [
            {"code": "1100", "debit": Decimal("3000")},
            {"code": "1000", "credit": Decimal("3000")},
        ],
    )

    bs = BalanceSheetService.compute(as_of=TODAY)
    _assert_balanced(bs, "multiple mixed movements")

    # Concrete check: 5,000 cash from deposits - 3,000 loan disbursement
    # = 2,000 cash; + 3,000 loans receivable; total 5,000 assets.
    # Liabilities: 5,000 member savings. Balance ✓
    assert bs.current.total_assets == Decimal("5000")
    assert bs.current.total_liabilities == Decimal("5000")
