"""Integration tests for sacco.savings_statement end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces all-zero body
  - GL 2000 (Member Savings) lands in withdrawable_total
  - GL 2020 (Interest Payable) is excluded -- only GL 2000 counts
  - total_savings = withdrawable + non_withdrawable
  - period_start / period_end appear as ISO strings in body
  - body is JSON-serializable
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
    # Both SET LOCAL and contextvar -- TrialBalanceService uses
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
        source_kind="test.savings_statement_seed",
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
        gen = get_generator("sacco.savings_statement")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_savings_statement import (
            SaccoSavingsStatementGenerator,
        )

        assert isinstance(gen, SaccoSavingsStatementGenerator)


class TestEmptyTenant:
    def test_empty_tenant_produces_all_zero_body(self, app, tenant):
        _set_tenant(tenant["id"])
        gen = get_generator("sacco.savings_statement")
        body = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        assert body["withdrawable_total"] == "0.00"
        assert body["non_withdrawable_total"] == "0.00"
        assert body["total_savings"] == "0.00"
        assert body["period_start"] == "2026-01-01"
        assert body["period_end"] == "2026-01-31"


class TestWithdrawableClassification:
    def test_gl_2000_lands_in_withdrawable(self, app, tenant):
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Member Savings", "liability")
        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("10000.00")),
                (savings.id, "credit", Decimal("10000.00")),
            ],
            posting_date=date(2026, 1, 15),
        )

        gen = get_generator("sacco.savings_statement")
        body = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        assert body["withdrawable_total"] == "10000.00"
        assert body["non_withdrawable_total"] == "0.00"
        assert body["total_savings"] == "10000.00"

    def test_gl_2020_interest_payable_excluded(self, app, tenant):
        """GL 2020 is interest accrual, not member savings balance."""
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Member Savings", "liability")
        interest = _make_gl(tenant["id"], "2020", "Interest Payable", "liability")

        # 5000 savings + 250 interest accrued
        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("5250.00")),
                (savings.id, "credit", Decimal("5000.00")),
                (interest.id, "credit", Decimal("250.00")),
            ],
            posting_date=date(2026, 1, 15),
        )

        gen = get_generator("sacco.savings_statement")
        body = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        # Only 2000 counts; 2020 excluded
        assert body["withdrawable_total"] == "5000.00"
        assert body["total_savings"] == "5000.00"

    def test_gl_2010_member_shares_excluded(self, app, tenant):
        """GL 2010 (shares) is equity/liability but NOT savings."""
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Member Savings", "liability")
        shares = _make_gl(tenant["id"], "2010", "Member Shares", "liability")

        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("7000.00")),
                (savings.id, "credit", Decimal("5000.00")),
                (shares.id, "credit", Decimal("2000.00")),
            ],
            posting_date=date(2026, 1, 15),
        )

        gen = get_generator("sacco.savings_statement")
        body = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        assert body["withdrawable_total"] == "5000.00"
        assert body["total_savings"] == "5000.00"


class TestBodyShape:
    def test_body_is_json_serializable(self, app, tenant):
        _set_tenant(tenant["id"])
        gen = get_generator("sacco.savings_statement")
        body = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        import json

        # Must not raise -- JSONB persistence requires this.
        json.dumps(body)

    def test_uses_period_end_as_as_of(self, app, tenant):
        """Trial balance respects as_of: postings AFTER period_end excluded.

        Balance-sheet accounts (like GL 2000, Member Savings, a liability)
        CARRY FORWARD across periods -- a prior-period deposit remains in
        the balance. So this test checks the distinct, meaningful property:
        postings dated after `period_end` are not yet in the trial-balance
        snapshot. That is what the `as_of` parameter controls.
        """
        _set_tenant(tenant["id"])
        cash = _make_gl(tenant["id"], "1000", "Cash", "asset")
        savings = _make_gl(tenant["id"], "2000", "Member Savings", "liability")

        # Post mid-January
        _post_entry(
            tenant["id"],
            [
                (cash.id, "debit", Decimal("333.00")),
                (savings.id, "credit", Decimal("333.00")),
            ],
            posting_date=date(2026, 1, 15),
        )

        gen = get_generator("sacco.savings_statement")

        # January statement: the Jan 15 posting IS included
        body_jan = gen.generate(
            tenant,
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
        assert body_jan["withdrawable_total"] == "333.00"
        assert body_jan["period_end"] == "2026-01-31"

        # December 2025 statement: the Jan 15 posting is FUTURE, must be
        # excluded from the trial-balance snapshot as of Dec 31
        body_dec = gen.generate(
            tenant,
            date(2025, 12, 1),
            date(2025, 12, 31),
        )
        assert body_dec["withdrawable_total"] == "0.00"
        assert body_dec["period_end"] == "2025-12-31"
