"""Integration tests for interest accrual and posting.

Reuses the branch/member/account helpers from
``test_savings_transactions.py``. The cleanup fixture here is
identical — same tables, same order — because these tests also write
to the savings tables.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import JournalEntry
from app.tenants.identity.models import Role
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsTransaction
from app.tenants.savings.services import (
    account_service,
    interest_service,
    product_service,
    transaction_service,
)
from app.tenants.savings.services.account_service import AccountError

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_savings(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
                    "DELETE FROM savings_transactions",
                    "DELETE FROM savings_accounts",
                    "DELETE FROM savings_product_rates",
                    "DELETE FROM savings_products",
                    "DELETE FROM member_documents",
                    "DELETE FROM beneficiaries",
                    "DELETE FROM next_of_kin",
                    "DELETE FROM members",
                ):
                    cur.execute(stmt)
                conn.commit()
            finally:
                cur.close()
        finally:
            conn.close()
        clear_all()

    _wipe()
    yield
    _wipe()


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


def _ensure_branch(t):
    b = Branch.query.filter(Branch.active.is_(True)).first()
    if b is None:
        b = Branch(tenant_id=t.id, code="MAIN", name="Main", active=True)
        db.session.add(b)
        db.session.flush()
    return b.id


def _make_member(t, branch_id, phone="0772999999"):
    m = MemberService.create(
        tenant_id=t.id,
        actor_id=None,
        data={
            "first_name": "Int",
            "last_name": "Tester",
            "phone": phone,
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch_id,
        },
    )
    return m.id


def _setup(t, *, rate="6.00", opened_on=None, balance=Decimal("1000000")):
    """Create branch/member/product/account and seed a starting balance.

    The deposit is backdated to ``opened_on`` so the balance history
    reflects the test's intended window rather than today's clock.
    Without this, ``SavingsTransaction.posted_at`` defaults to
    ``datetime.now``, and accrual for any earlier day sees balance 0.

    The product code carries a short UUID so two ``_setup`` calls in
    one test do not collide on the ``(tenant_id, code)`` unique
    constraint.
    """
    when = opened_on or date.today()
    when_dt = datetime(
        when.year,
        when.month,
        when.day,
        tzinfo=UTC,
    )

    b = _ensure_branch(t)
    m = _make_member(t, b)

    code = f"t_int_{rate.replace('.', '_')}_{uuid.uuid4().hex[:6]}"
    p = product_service.create_product(
        code=code,
        name="Interest product",
        interest_method="average_daily_balance",
        interest_rate=rate,
        minimum_balance="0",
    )
    product_service.set_rate(
        p.id,
        annual_rate=rate,
        effective_from=date(when.year, when.month, 1),
    )

    acct = account_service.open_account(member_id=m, product_id=p.id)
    acct.opened_at = when_dt

    if balance and balance > 0:
        txn = transaction_service.deposit(
            account_id=acct.id,
            amount=balance,
            actor_id=None,
        )
        txn.posted_at = when_dt
    db.session.flush()
    return acct


# ---------------------------------------------------------------------------
# Accrual (no posting)
# ---------------------------------------------------------------------------


def test_accrue_one_day_adds_expected_amount(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        amt = interest_service.accrue_account(
            account=acct,
            as_of=date(2026, 10, 1),
        )
        # 1,000,000 × 6 / 12 / 31 / 100 = 161.290322...
        assert amt.quantize(Decimal("0.000001")) == Decimal("161.290323")
        assert acct.last_accrual_date == date(2026, 10, 1)
        assert acct.interest_accrued_unposted.quantize(Decimal("0.000001")) == Decimal("161.290323")


def test_accrue_range_full_month(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        for day in range(1, 32):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        # 31 days × 161.290322... = 5000.00
        assert acct.interest_accrued_unposted.quantize(Decimal("0.01")) == Decimal("5000.00")


def test_accrue_idempotent_same_day(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        interest_service.accrue_account(
            account=acct,
            as_of=date(2026, 10, 1),
        )
        # Second call for same day adds nothing.
        second = interest_service.accrue_account(
            account=acct,
            as_of=date(2026, 10, 1),
        )
        assert second == Decimal("0")


def test_accrue_skips_inactive_product(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        product_service.deactivate_product(acct.product_id)
        count = interest_service.accrue_all_active(
            as_of=date(2026, 10, 5),
        )
        assert count == 0


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------


def test_post_credits_balance_and_writes_journal(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        for day in range(1, 32):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        txn = interest_service.post_account(
            account=acct,
            posting_date=date(2026, 10, 31),
        )
        assert txn is not None
        assert txn.kind == "interest"
        assert txn.amount == Decimal("5000.00")
        assert acct.balance == Decimal("1005000.00")
        assert acct.interest_accrued_unposted == Decimal("0")

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="savings.interest",
                source_id=txn.id,
            )
            .one()
        )
        lines = {l.account.code: l for l in entry.lines}
        assert lines["5000"].debit == Decimal("5000.00")
        assert lines["2000"].credit == Decimal("5000.00")


def test_post_zero_accrual_writes_nothing(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(tenant_model, opened_on=date(2026, 10, 1))
        txn = interest_service.post_account(
            account=acct,
            posting_date=date(2026, 10, 31),
        )
        assert txn is None
        assert acct.balance == Decimal("1000000.00")


def test_post_sub_cent_accrual_is_discarded(app, tenant_model):
    """A monthly accrual below 0.005 rounds to zero; nothing is posted."""
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="0.01",
            opened_on=date(2026, 10, 31),
            balance=Decimal("1"),
        )
        interest_service.accrue_account(
            account=acct,
            as_of=date(2026, 10, 31),
        )
        # Daily: 1 × 0.01 / 12 / 31 / 100 = 0.0000002688...
        # Rounded to cent: 0.00.
        txn = interest_service.post_account(
            account=acct,
            posting_date=date(2026, 10, 31),
        )
        assert txn is None
        # Accumulator is reset whether or not anything was posted.
        assert acct.interest_accrued_unposted == Decimal("0")


def test_post_all_processes_every_account(app, tenant_model):
    with tenant_context(tenant_model):
        for _i, balance in enumerate(["500000", "750000"], start=1):
            acct = _setup(
                tenant_model,
                rate="6.00",
                opened_on=date(2026, 10, 1),
                balance=Decimal(balance),
            )
            for day in range(1, 32):
                interest_service.accrue_account(
                    account=acct,
                    as_of=date(2026, 10, day),
                )
        count = interest_service.post_all(
            posting_date=date(2026, 10, 31),
        )
        # Both accounts get interest.
        assert count == 2


# ---------------------------------------------------------------------------
# The exit criterion
# ---------------------------------------------------------------------------


def test_interest_accrual_exact_to_the_cent(app, tenant_model):
    """ADR-0024's exit-criterion test.

    Synthetic October 2026, principal 1,000,000 UGX, rate 6%.
    Expected interest = 1,000,000 × 6% / 12 = 5,000.00 UGX exactly.
    """
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="6.00",
            opened_on=date(2026, 10, 1),
            balance=Decimal("1000000"),
        )
        for day in range(1, 32):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        txn = interest_service.post_account(
            account=acct,
            posting_date=date(2026, 10, 31),
        )
        assert txn.amount == Decimal("5000.00")


# ---------------------------------------------------------------------------
# settle_and_close (ADR-0024 §D11)
# ---------------------------------------------------------------------------


def test_settle_and_close_pays_interest_then_principal(
    app,
    tenant_model,
):
    """Close an account with accrued interest.

    Member deposits 1,000,000 on Oct 1 at 6%. Accrues through Oct 20
    (20 days) — 20 × 1,000,000 × 6 / 12 / 31 / 100 = 3225.8064...,
    rounds to 3225.81. The close pays 1,003,225.81 out.
    """
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="6.00",
            opened_on=date(2026, 10, 1),
            balance=Decimal("1000000"),
        )
        # Accrue daily through Oct 19 as the runner would have.
        for day in range(1, 20):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        # Close on Oct 20.
        account_service.settle_and_close(
            account_id=acct.id,
            actor_id=None,
        )

        refreshed = account_service.get_account(acct.id)
        assert refreshed.status == "closed"
        assert refreshed.balance == Decimal("0.00")
        assert refreshed.interest_accrued_unposted == Decimal("0")

        kinds = [
            t.kind
            for t in SavingsTransaction.query.filter_by(
                account_id=acct.id,
            )
            .order_by(SavingsTransaction.id)
            .all()
        ]
        # Original deposit, interest, closing withdrawal.
        assert kinds == ["deposit", "interest", "withdrawal"]


def test_settle_and_close_zero_balance_with_accrued_interest(
    app,
    tenant_model,
):
    """Zero balance, but the rate applied to non-zero days earlier."""
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="6.00",
            opened_on=date(2026, 10, 1),
            balance=Decimal("1000000"),
        )
        # Withdraw the principal mid-month, leaving zero.
        transaction_service.withdraw(
            account_id=acct.id,
            amount=Decimal("1000000"),
            actor_id=None,
            override_minimum=True,
        )
        # Accrue through Oct 10 (days 1-9 had balance).
        for day in range(1, 10):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        account_service.settle_and_close(
            account_id=acct.id,
            actor_id=None,
        )
        refreshed = account_service.get_account(acct.id)
        assert refreshed.status == "closed"
        assert refreshed.balance == Decimal("0")


def test_settle_and_close_refuses_already_closed(app, tenant_model):
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="6.00",
            opened_on=date(2026, 10, 1),
            balance=Decimal("1000"),
        )
        account_service.settle_and_close(
            account_id=acct.id,
            actor_id=None,
        )
        with pytest.raises(AccountError, match="already closed"):
            account_service.settle_and_close(
                account_id=acct.id,
                actor_id=None,
            )


def test_settle_and_close_produces_balanced_journal(
    app,
    tenant_model,
):
    """Every leg of the close is a balanced journal entry."""
    with tenant_context(tenant_model):
        acct = _setup(
            tenant_model,
            rate="6.00",
            opened_on=date(2026, 10, 1),
            balance=Decimal("1000000"),
        )
        for day in range(1, 20):
            interest_service.accrue_account(
                account=acct,
                as_of=date(2026, 10, day),
            )
        account_service.settle_and_close(
            account_id=acct.id,
            actor_id=None,
        )

        entries = JournalEntry.query.filter_by(
            tenant_id=tenant_model.id,
        ).all()
        for entry in entries:
            debits = sum(
                (line.debit for line in entry.lines),
                Decimal("0"),
            )
            credits = sum(
                (line.credit for line in entry.lines),
                Decimal("0"),
            )
            assert debits == credits, (
                f"unbalanced entry {entry.id}: " f"debits={debits} credits={credits}"
            )
