"""Integration tests for sacco.investment end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces zero body with None ratios
  - a tenant with shares + savings produces expected core capital
    and total deposits

Setup creates GL accounts and posts balanced entries directly (no
GLService path) so the test can seed precise balances.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.core.tenancy.context import set_tenant as _set_ctx
from app.extensions import db as _db
from app.platform.tenants.models import Tenant as _Tenant
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.regulatory.returns import get_generator


def _set_tenant(tenant_id):
    # Both SET LOCAL and contextvar -- BalanceSheetService uses
    # get_tenant_id().
    obj = _db.session.get(_Tenant, int(tenant_id))
    if obj is None:
        raise ValueError(f"Tenant id {tenant_id} not found")
    _set_ctx(obj)
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def _make_gl(tenant_id, code, name, typ):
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
    debit_total = sum(
        (amt for _, side, amt in lines if side == "debit"),
        start=Decimal("0"),
    )
    credit_total = sum(
        (amt for _, side, amt in lines if side == "credit"),
        start=Decimal("0"),
    )
    assert debit_total == credit_total
    entry = JournalEntry(
        tenant_id=tenant_id,
        posting_date=posting_date,
        source_kind="test.investment_seed",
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


class TestRegistration:
    def test_generator_is_registered(self):
        gen = get_generator("sacco.investment")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_investment import (
            SaccoInvestmentGenerator,
        )

        assert isinstance(gen, SaccoInvestmentGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.investment").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        for key in (
            "1.1_core_capital",
            "1.2_total_assets",
            "1.3_total_deposits",
            "1.4_non_earning_assets",
            "1.5_financial_assets",
            "1.6_land_and_building",
        ):
            assert body[key] == "0.00", key
        assert body["2.1_land_to_assets_pct"] == "None"
        assert body["3.0_financial_to_core_pct"] == "None"
        assert body["3.1_max_non_govt_pct"] == "40.00"

    def test_real_postings_produce_expected_ratios(
        self,
        db_session,
        tenant,
    ):
        # Cash 1500, savings 1000, shares 500, income 100, fixed assets 100
        # Balanced: DR cash 1600, DR fixed 100, CR savings 1000,
        # CR shares 500, CR income 100 -- DR=1700, CR=1600. NOT balanced.
        # Rebalance: DR cash 1500, DR fixed 200, CR savings 1000,
        # CR shares 500, CR income 200. Assets 1700, L 1000, E 500+200=700.
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        fixed = _make_gl(tenant["id"], "1200", "Fixed Assets", "asset")
        savings = _make_gl(tenant["id"], "2000", "Savings", "liability")
        shares = _make_gl(tenant["id"], "2010", "Shares", "liability")
        income = _make_gl(
            tenant["id"],
            "4000",
            "Interest Income - Loans",
            "income",
        )

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1500")),
                (fixed.id, "debit", Decimal("200")),
                (savings.id, "credit", Decimal("1000")),
                (shares.id, "credit", Decimal("500")),
                (income.id, "credit", Decimal("200")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.investment").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Assets: 1500 + 200 = 1700
        assert body["1.2_total_assets"] == "1700.00"
        # Deposits: savings only = 1000
        assert body["1.3_total_deposits"] == "1000.00"
        # Non-earning / land+building: 200
        assert body["1.4_non_earning_assets"] == "200.00"
        assert body["1.6_land_and_building"] == "200.00"
        # Core capital: 500 shares + 0 retained + 50% of 200 surplus = 600
        assert body["1.1_core_capital"] == "600.00"
        # Land ratio: 200 / 1700 * 100 = 11.76
        assert body["2.1_land_to_assets_pct"] == "11.76"
        # Financial ratio: 0 / 600 = 0.00; excess = 0 - 40 = -40
        assert body["3.0_financial_to_core_pct"] == "0.00"
        assert body["3.2_excess_deficit_pct"] == "-40.00"

    def test_core_capital_haircut_applies(self, db_session, tenant):
        # Just shares and income: shares 1000, income 400
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        shares = _make_gl(tenant["id"], "2010", "Shares", "liability")
        income = _make_gl(
            tenant["id"],
            "4000",
            "Interest Income - Loans",
            "income",
        )

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1400")),
                (shares.id, "credit", Decimal("1000")),
                (income.id, "credit", Decimal("400")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.investment").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Core capital = 1000 shares + 0 + 50% * 400 = 1200
        # Without haircut it would be 1400; with haircut it is 1200.
        assert body["1.1_core_capital"] == "1200.00"
