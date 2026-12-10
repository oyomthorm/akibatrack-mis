"""Integration test for sacco.liquidity generator end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - the generator produces a well-shaped body from a real (populated)
    chart of accounts

Setup creates GL accounts and posts balanced journal entries directly
(no GLService path) so the test can seed precise balances without
pulling in source-kind validation.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.regulatory.returns import get_generator


def _set_tenant(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def _make_gl(tenant_id, code, name, typ):
    # ProvisioningService.create (called by the tenant fixture) seeds
    # the standard chart on first use; on subsequent tests, accounts
    # persist across _wipe_tenant_tables (which does not wipe
    # gl_accounts). Query-then-insert so the helper is idempotent
    # regardless of seed state.
    existing = GLAccount.query.filter_by(
        tenant_id=tenant_id,
        code=code,
    ).first()
    if existing is not None:
        return existing
    a = GLAccount(
        tenant_id=tenant_id,
        code=code,
        name=name,
        type=typ,
        active=True,
    )
    _db.session.add(a)
    _db.session.flush()
    return a


def _post_entry(tenant_id, lines, *, posting_date):
    """lines = [(account_id, 'debit'|'credit', Decimal)]"""
    debit_total = sum(
        (amt for _, side, amt in lines if side == "debit"),
        start=Decimal("0"),
    )
    credit_total = sum(
        (amt for _, side, amt in lines if side == "credit"),
        start=Decimal("0"),
    )
    assert debit_total == credit_total, f"unbalanced: {debit_total} != {credit_total}"
    entry = JournalEntry(
        tenant_id=tenant_id,
        posting_date=posting_date,
        source_kind="test.sacco_liquidity_seed",
        total_debit=debit_total,
        total_credit=credit_total,
    )
    _db.session.add(entry)
    _db.session.flush()
    for account_id, side, amt in lines:
        _db.session.add(
            JournalLine(
                tenant_id=tenant_id,
                entry_id=entry.id,
                account_id=account_id,
                debit=amt if side == "debit" else Decimal("0"),
                credit=amt if side == "credit" else Decimal("0"),
            )
        )
    _db.session.flush()
    return entry


class TestRegistration:
    def test_generator_is_registered(self):
        gen = get_generator("sacco.liquidity")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_liquidity import (
            SaccoLiquidityGenerator,
        )

        assert isinstance(gen, SaccoLiquidityGenerator)


class TestEndToEnd:
    def test_generator_produces_body_from_real_chart(
        self,
        db_session,
        tenant,
    ):
        _set_tenant(tenant["id"])

        cash = _make_gl(tenant["id"], "1000", "Cash on Hand", "asset")
        bank = _make_gl(tenant["id"], "1010", "Bank - Main", "asset")
        momo = _make_gl(tenant["id"], "1020", "MoMo Collection", "asset")
        savings = _make_gl(
            tenant["id"],
            "2000",
            "Member Savings",
            "liability",
        )
        dividends = _make_gl(
            tenant["id"],
            "2030",
            "Dividends Payable",
            "liability",
        )

        # Balanced entry:
        #   DR Cash   5000
        #   DR Bank   10000
        #   DR MoMo   3000
        #   CR Savings 17000
        #   CR Dividends 1000
        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("5000.00")),
                (bank.id, "debit", Decimal("10000.00")),
                (momo.id, "debit", Decimal("3000.00")),
                (savings.id, "credit", Decimal("17000.00")),
                (dividends.id, "credit", Decimal("1000.00")),
            ],
            posting_date=date(2026, 9, 15),
        )

        gen = get_generator("sacco.liquidity")
        body = gen.generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Liquid: 1.1 = 5000, 2.1 = 10000, 3.2 = 3000 -> 5 = 18000
        assert body["1.1_local_notes_coins"] == "5000.00"
        assert body["2.1_balance_with_banks"] == "10000.00"
        assert body["3.2_balance_other_fin"] == "3000.00"
        assert body["5_net_liquid_assets"] == "18000.00"

        # Deposits: 6.3 = 17000, dividends 7.3 = 1000, 8.2 = 18000
        assert body["6.1_member_deposits"] == "17000.00"
        assert body["6.3_total_deposits"] == "17000.00"
        assert body["7.1_matured"] == "1000.00"
        assert body["7.3_total_other_liabilities"] == "1000.00"
        assert body["8.2_total_short_term_liabilities"] == "18000.00"

        # Ratio: 18000 / 18000 = 100.00%, excess = 85.00
        assert body["8.3_ratio_pct"] == "100.00"
        assert body["8.5_excess_deficit"] == "85.00"

    def test_generator_handles_empty_chart(self, db_session, tenant):
        _set_tenant(tenant["id"])
        gen = get_generator("sacco.liquidity")
        body = gen.generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        assert body["5_net_liquid_assets"] == "0.00"
        assert body["8.2_total_short_term_liabilities"] == "0.00"
        assert body["8.3_ratio_pct"] is None
        assert body["8.5_excess_deficit"] is None
