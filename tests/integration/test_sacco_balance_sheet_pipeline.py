"""Integration tests for sacco.balance_sheet end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces all-zero body
  - 2010 (Member Shares) is reclassified from ADR liabilities to
    UMRA Form 5 line 11 (Share Capital), preserving the total
  - the computed "Current Period Net Income" (IS through as_of)
    lands on line 13.2 (Current year surplus)
  - assets == liabilities + equity invariant holds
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
    # get_tenant_id() which reads the contextvar.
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
    assert debit_total == credit_total, f"unbalanced: {debit_total} != {credit_total}"
    entry = JournalEntry(
        tenant_id=tenant_id,
        posting_date=posting_date,
        source_kind="test.balance_sheet_seed",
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
        gen = get_generator("sacco.balance_sheet")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_balance_sheet import (
            SaccoBalanceSheetGenerator,
        )

        assert isinstance(gen, SaccoBalanceSheetGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.balance_sheet").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        for key in (
            "1.1_cash_in_hand",
            "1.2_cash_at_bank",
            "4.1_gross_loan_portfolio",
            "7_saving_deposits",
            "11_share_capital",
            "total_assets",
            "total_liabilities",
            "total_equity",
            "difference",
        ):
            assert body[key] == "0.00", key

    def test_2010_reclassified_from_liabilities_to_equity(
        self,
        db_session,
        tenant,
    ):
        # Seed chart and post: DR cash 1500, CR savings 1000,
        # CR member shares 500. ADR classifies 2010 as liability;
        # UMRA Form 5 line 11 is Share Capital (equity).
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash on Hand", "asset")
        savings = _make_gl(
            tenant["id"],
            "2000",
            "Member Savings",
            "liability",
        )
        shares = _make_gl(
            tenant["id"],
            "2010",
            "Member Shares",
            "liability",
        )

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1500")),
                (savings.id, "credit", Decimal("1000")),
                (shares.id, "credit", Decimal("500")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.balance_sheet").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # 2010 went to equity line 11, NOT to liabilities
        assert body["11_share_capital"] == "500.00"
        assert body["7_saving_deposits"] == "1000.00"
        assert body["8_short_term_deposits"] == "0.00"

        # Balance holds
        assert body["total_assets"] == "1500.00"
        assert body["total_liabilities"] == "1000.00"
        assert body["total_equity"] == "500.00"
        assert body["difference"] == "0.00"

    def test_computed_net_income_appears_in_line_13_2(
        self,
        db_session,
        tenant,
    ):
        # Post cash + income: DR cash 1600, CR savings 1000,
        # CR member shares 500, CR interest income 100.
        # The 100 of income shows in equity line 13.2 (computed).
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash on Hand", "asset")
        savings = _make_gl(
            tenant["id"],
            "2000",
            "Member Savings",
            "liability",
        )
        shares = _make_gl(
            tenant["id"],
            "2010",
            "Member Shares",
            "liability",
        )
        interest_income = _make_gl(
            tenant["id"],
            "4000",
            "Interest Income - Loans",
            "income",
        )

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1600")),
                (savings.id, "credit", Decimal("1000")),
                (shares.id, "credit", Decimal("500")),
                (interest_income.id, "credit", Decimal("100")),
            ],
            posting_date=date(2026, 9, 15),
        )

        body = get_generator("sacco.balance_sheet").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # 100 of income shows as current-year surplus in equity
        assert body["13.2_current_year_surplus"] == "100.00"
        assert body["13.1_prior_year_retained"] == "0.00"
        assert body["13_retained_earnings"] == "100.00"

        # Balance: assets 1600 == L 1000 + E 500 + 100 == 1600
        assert body["total_assets"] == "1600.00"
        assert body["total_liabilities_equity"] == "1600.00"
        assert body["difference"] == "0.00"
