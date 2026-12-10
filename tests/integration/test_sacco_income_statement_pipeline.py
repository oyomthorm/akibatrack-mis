"""Integration tests for sacco.income_statement end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces all-zero body
  - with real GL postings, Form 6 line 14 equals the ADR-0041 net
    income computed by IncomeStatementService (the invariant the
    generator's reconcile() guard enforces at runtime)

Setup creates GL accounts and posts balanced entries directly (no
GLService path) so the test can seed precise balances.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.regulatory.returns import get_generator
from app.tenants.reports.services.income_statement_service import (
    IncomeStatementService,
)
from app.tenants.reports.services.period import ReportPeriod


def _set_tenant(tenant_id):
    # SET LOCAL governs RLS; set_tenant() also updates the Python
    # contextvar that IncomeStatementService reads via get_tenant_id().
    # Both are needed: services that rely solely on RLS (e.g.
    # TrialBalanceService) work with SET LOCAL alone, but any service
    # that adds an explicit WHERE tenant_id = <ctx> filter silently
    # returns nothing if the contextvar is unset. Mirrors the pattern
    # in app.conftest.use_tenant.
    from app.core.tenancy.context import set_tenant as _set_ctx
    from app.platform.tenants.models import Tenant as _Tenant

    obj = _db.session.get(_Tenant, int(tenant_id))
    if obj is None:
        raise ValueError(f"Tenant id {tenant_id} not found in the current session")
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
        source_kind="test.income_statement_seed",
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
        gen = get_generator("sacco.income_statement")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_income_statement import (
            SaccoIncomeStatementGenerator,
        )

        assert isinstance(gen, SaccoIncomeStatementGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.income_statement").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        for key in (
            "2.1_interest_on_portfolio",
            "2_subtotal",
            "4.2_interest_on_deposits",
            "4_subtotal",
            "5_net_financial_income",
            "8_net_operating_income",
            "14_net_income",
        ):
            assert body[key] == "0.00", key

    def test_line_14_matches_adr_net_income(self, db_session, tenant):
        _set_tenant(tenant["id"])

        # Seed chart accounts for the income-statement codes we use.
        int_income = _make_gl(
            tenant["id"],
            "4000",
            "Interest Income - Loans",
            "income",
        )
        int_expense = _make_gl(
            tenant["id"],
            "5000",
            "Interest Expense - Savings",
            "expense",
        )
        staff_costs = _make_gl(
            tenant["id"],
            "5010",
            "Staff Costs",
            "expense",
        )

        # Balanced entry:
        #   DR Cash (misc)                   1300
        #   DR Interest Expense              200
        #   DR Staff Costs                   300
        #   CR Interest Income (Loans)       1800
        # Sum: DR = 1800, CR = 1800.
        cash = _make_gl(tenant["id"], "1000", "Cash on Hand", "asset")
        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("1300")),
                (int_expense.id, "debit", Decimal("200")),
                (staff_costs.id, "debit", Decimal("300")),
                (int_income.id, "credit", Decimal("1800")),
            ],
            posting_date=date(2026, 9, 15),
        )

        period = ReportPeriod(start=date(2026, 9, 1), end=date(2026, 9, 30))
        stmt = IncomeStatementService.compute(period)
        adr_net = stmt.current.net_income

        body = get_generator("sacco.income_statement").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

        # ADR net income: (1800 - 200) - 300 = 1300
        assert adr_net == Decimal("1300")
        assert Decimal(body["14_net_income"]) == adr_net

        # Spot-check the populated lines
        assert body["2.1_interest_on_portfolio"] == "1800.00"
        assert body["4.2_interest_on_deposits"] == "200.00"
        assert body["7.1_personal"] == "300.00"
        assert body["5_net_financial_income"] == "1600.00"  # 1800 - 200
        assert body["8_net_operating_income"] == "1300.00"  # 1600 - 300
