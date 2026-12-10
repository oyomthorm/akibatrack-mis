"""Integration tests for sacco.other_disclosures end-to-end.

Verifies:
  - the generator is registered
  - empty tenant produces all-zero body with None ratios
  - a tenant with real GL postings produces coherent cross-form
    figures (Form 7 lines match the underlying Forms 1, 3, 4)
  - the assemble invariants hold: 4.1 = Form 3's core capital,
    5.1 = Form 4's ratio (if defined)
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
        source_kind="test.other_disclosures_seed",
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
        gen = get_generator("sacco.other_disclosures")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_other_disclosures import (
            SaccoOtherDisclosuresGenerator,
        )

        assert isinstance(gen, SaccoOtherDisclosuresGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.other_disclosures").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        for key in (
            "1.1_gross_npl",
            "1.2_interest_in_suspense",
            "1.3_total_npl",
            "1.4_allowance",
            "1.5_net_npl",
            "4.1_core_capital",
            "4.2_institutional_capital",
        ):
            assert body[key] == "0.00", key
        for key in (
            "4.3_core_to_assets_pct",
            "5.1_liquidity_pct",
            "6.1_land_to_assets_pct",
            "6.4_financial_to_assets_pct",
        ):
            assert body[key] == "None", key

    def test_real_postings_produce_coherent_figures(
        self,
        db_session,
        tenant,
    ):
        # Cash 2000, savings 1000, shares 500, income 500.
        # Assets 2000, L 1000, E 1000 (shares 500 + income 500).
        # Core capital = 500 + 50%*500 = 750
        # Liquidity = 2000 / 1000 (savings) = 200.00%
        # Land = 0 (no 1200 postings)
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Savings", "liability")
        shares = _make_gl(tenant["id"], "2010", "Shares", "liability")
        income = _make_gl(
            tenant["id"],
            "4000",
            "Interest Income",
            "income",
        )

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("2000")),
                (savings.id, "credit", Decimal("1000")),
                (shares.id, "credit", Decimal("500")),
                (income.id, "credit", Decimal("500")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.other_disclosures").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Core capital = 750
        assert body["4.1_core_capital"] == "750.00"
        # No NPL (no loan accounts)
        assert body["1.3_total_npl"] == "0.00"
        # Liquidity = 2000 / 1000 = 200%
        assert body["5.1_liquidity_pct"] == "200.00"
        # Land = 0/2000 = 0%
        assert body["6.1_land_to_assets_pct"] == "0.00"

    def test_cross_form_consistency(self, db_session, tenant):
        # Verify Form 7's capital figures agree with Form 3's, and
        # Form 7's liquidity figure agrees with Form 4's, for the same
        # underlying state.
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Savings", "liability")
        shares = _make_gl(tenant["id"], "2010", "Shares", "liability")

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1000")),
                (savings.id, "credit", Decimal("500")),
                (shares.id, "credit", Decimal("500")),
            ],
            posting_date=date(2026, 9, 15),
        )

        f7 = get_generator("sacco.other_disclosures").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        f3 = get_generator("sacco.capital_adequacy").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        f4 = get_generator("sacco.liquidity").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Capital agrees
        assert f7["4.1_core_capital"] == f3["1.1.12_core_capital"]
        assert f7["4.2_institutional_capital"] == f3["1.1.13_institutional_capital"]
        # Liquidity agrees
        assert f7["5.1_liquidity_pct"] == f4["8.3_ratio_pct"]
