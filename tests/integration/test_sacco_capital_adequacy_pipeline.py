"""Integration tests for sacco.capital_adequacy end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces all-zero body
  - a tenant with shares + retained + income produces the expected
    core capital under the A4-resolved composition (Form 3 with 50%
    current-surplus haircut)
  - Form 3's core capital agrees with Form 2's for the same tenant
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
        source_kind="test.capital_adequacy_seed",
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
        gen = get_generator("sacco.capital_adequacy")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_capital_adequacy import (
            SaccoCapitalAdequacyGenerator,
        )

        assert isinstance(gen, SaccoCapitalAdequacyGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.capital_adequacy").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        assert body["1.1.12_core_capital"] == "0.00"
        assert body["4.3_total_assets"] == "0.00"
        assert body["4.6_core_capital_to_assets_pct"] == "None"
        assert body["4.7_min_core_capital_to_assets_pct"] == "10.00"

    def test_real_postings_produce_expected_capital(
        self,
        db_session,
        tenant,
    ):
        # Cash 1400, shares 1000, income 400.
        # Core capital = 1000 shares + 0 retained + 50% * 400 = 1200
        # Assets = 1400 (all cash)
        # Ratio = 1200 / 1400 * 100 = 85.71%
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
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
                (cash.id, "debit", Decimal("1400")),
                (shares.id, "credit", Decimal("1000")),
                (income.id, "credit", Decimal("400")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.capital_adequacy").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        assert body["1.1.1_share_capital"] == "1000.00"
        assert body["1.1.4_current_surplus_50pct"] == "200.00"
        assert body["1.1.12_core_capital"] == "1200.00"
        assert body["4.3_total_assets"] == "1400.00"
        assert body["4.4_minimum_core_capital"] == "140.00"
        assert body["4.6_core_capital_to_assets_pct"] == "85.71"
        assert body["4.7_min_core_capital_to_assets_pct"] == "10.00"

    def test_core_capital_matches_form2(self, db_session, tenant):
        # Same tenant state must produce the same core capital from
        # both Form 2 (sacco.investment) and Form 3 (this generator).
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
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
                (cash.id, "debit", Decimal("1500")),
                (shares.id, "credit", Decimal("1000")),
                (income.id, "credit", Decimal("500")),
            ],
            posting_date=date(2026, 9, 15),
        )

        form3 = get_generator("sacco.capital_adequacy").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        form2 = get_generator("sacco.investment").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # Both must produce the same core capital: 1000 + 50%*500 = 1250
        assert form3["1.1.12_core_capital"] == "1250.00"
        assert form2["1.1_core_capital"] == "1250.00"
        assert form3["1.1.12_core_capital"] == form2["1.1_core_capital"]
