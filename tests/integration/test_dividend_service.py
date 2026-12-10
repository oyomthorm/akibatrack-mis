"""Integration tests for the dividend service (Phase 3 Part 6a).

Follows the fixture and cleanup conventions of
``tests/integration/test_shares_transactions.py``. Member and
Branch factories introspect the models so the helpers survive
column-name differences.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    select,
)

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import JournalEntry, JournalLine
from app.tenants.members.models import Member
from app.tenants.organization.models import Branch
from app.tenants.shares.models import (
    DividendAllocation,
    DividendDeclaration,
    ShareAccount,
    ShareProduct,
    ShareTransaction,
)
from app.tenants.shares.services.dividend_service import (
    DividendError,
    declare_and_allocate,
)

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_dividends(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM dividend_allocations",
                    "DELETE FROM dividend_declarations",
                    "DELETE FROM share_transactions",
                    "DELETE FROM share_accounts",
                    "DELETE FROM share_products",
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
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
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


# ---------------------------------------------------------------------------
# Generic column-filling helper
# ---------------------------------------------------------------------------


def _fill_required(model, base: dict) -> dict:
    """Fill non-nullable columns of ``model`` that have no default.

    ``base`` provides the values we care about. Any other required
    column gets a type-appropriate value. FK columns left unfilled
    are the caller's responsibility.
    """
    table = model.__table__
    kwargs = dict(base)
    now = datetime.now(UTC)
    for col in table.columns:
        if col.name in kwargs or col.primary_key:
            continue
        if col.nullable or col.server_default is not None:
            continue
        if col.default is not None:
            continue
        if col.foreign_keys:
            # Leave FK alone — caller must supply it.
            continue
        t = col.type
        if isinstance(t, String):
            n = getattr(t, "length", None) or 8
            kwargs[col.name] = "X" * min(n, 8)
        elif isinstance(t, Text):
            kwargs[col.name] = ""
        elif isinstance(t, Integer):
            kwargs[col.name] = 0
        elif isinstance(t, Numeric):
            kwargs[col.name] = Decimal("0")
        elif isinstance(t, Boolean):
            kwargs[col.name] = False
        elif isinstance(t, DateTime):
            kwargs[col.name] = now
        elif isinstance(t, Date):
            kwargs[col.name] = now.date()
        elif isinstance(t, LargeBinary):
            kwargs[col.name] = b""
    return kwargs


# ---------------------------------------------------------------------------
# Setup helpers
# ---------------------------------------------------------------------------


def _ensure_branch(tenant_id: int) -> Branch:
    """Get or create a Branch for the tenant."""
    b = Branch.query.filter_by(tenant_id=tenant_id).first()
    if b is not None:
        return b

    base = {"tenant_id": tenant_id}
    for name in ("code", "branch_code"):
        if name in Branch.__table__.columns:
            base[name] = "MAIN"
            break
    for name in ("name", "branch_name"):
        if name in Branch.__table__.columns:
            base[name] = "Main Branch"
            break

    b = Branch(**_fill_required(Branch, base))
    db.session.add(b)
    db.session.flush()
    return b


def _make_member(tenant_id: int, number: str) -> Member:
    """Create a Member with a valid Branch."""
    branch = _ensure_branch(tenant_id)

    base = {"tenant_id": tenant_id, "branch_id": branch.id}
    for name in (
        "member_no",
        "member_number",
        "membership_number",
        "member_no",
        "number",
        "code",
    ):
        if name in Member.__table__.columns:
            base[name] = number
            break
    if "first_name" in Member.__table__.columns:
        base.setdefault("first_name", "Test")
    if "last_name" in Member.__table__.columns:
        base.setdefault("last_name", f"Member{number}")
    if "status" in Member.__table__.columns:
        base.setdefault("status", "active")

    m = Member(**_fill_required(Member, base))
    db.session.add(m)
    db.session.flush()
    return m


def _make_product(tenant_id: int, code: str = "ORD") -> ShareProduct:
    p = ShareProduct(
        tenant_id=tenant_id,
        code=code,
        name=f"Product {code}",
        par_value=Decimal("10000.00"),
        minimum_shares=0,
        active=True,
    )
    db.session.add(p)
    db.session.flush()
    return p


def _make_account(
    tenant_id: int,
    member_id: int,
    product_id: int,
) -> ShareAccount:
    a = ShareAccount(
        tenant_id=tenant_id,
        member_id=member_id,
        product_id=product_id,
        shares_held=0,
        opened_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db.session.add(a)
    db.session.flush()
    return a


def _add_txn(
    tenant_id: int,
    account_id: int,
    kind: str,
    shares: int,
    posted_at: datetime,
) -> ShareTransaction:
    t = ShareTransaction(
        tenant_id=tenant_id,
        account_id=account_id,
        kind=kind,
        shares=shares,
        amount=Decimal("10000.00") * shares,
        posted_at=posted_at,
    )
    db.session.add(t)
    db.session.flush()
    return t


def _three_equal_holders(
    tenant_id: int,
) -> tuple[ShareProduct, list[ShareAccount]]:
    product = _make_product(tenant_id)
    accounts: list[ShareAccount] = []
    for i in range(1, 4):
        m = _make_member(tenant_id, f"M{i:03d}")
        a = _make_account(tenant_id, m.id, product.id)
        _add_txn(
            tenant_id,
            a.id,
            "purchase",
            1,
            datetime(2026, 1, 15, 10, 0, tzinfo=UTC),
        )
        accounts.append(a)
    return product, accounts


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_basic_declaration(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        declaration = declare_and_allocate(
            total_amount=Decimal("100.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()

        assert declaration.id is not None
        assert declaration.total_amount == Decimal("100.00")
        assert declaration.total_shares == 3
        amounts = sorted(
            (a.amount for a in declaration.allocations),
            reverse=True,
        )
        assert amounts == [
            Decimal("33.34"),
            Decimal("33.33"),
            Decimal("33.33"),
        ]


def test_allocations_sum_to_declaration_total(tenant_model):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model.id)
        for i, share_count in enumerate([1, 2, 3, 5, 7], start=1):
            m = _make_member(tenant_model.id, f"M{i:03d}")
            a = _make_account(tenant_model.id, m.id, product.id)
            _add_txn(
                tenant_model.id,
                a.id,
                "purchase",
                share_count,
                datetime(2026, 1, 15, tzinfo=UTC),
            )

        declaration = declare_and_allocate(
            total_amount=Decimal("1000.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()

        total = sum(
            (a.amount for a in declaration.allocations),
            Decimal("0"),
        )
        assert total == Decimal("1000.00")


def test_rate_per_share_recorded(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        declaration = declare_and_allocate(
            total_amount=Decimal("60.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()
        assert declaration.rate_per_share == Decimal("20.000000")


def test_gl_entry_is_balanced(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        declaration = declare_and_allocate(
            total_amount=Decimal("100.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.flush()

        entry = db.session.execute(
            select(JournalEntry).where(
                JournalEntry.source_kind == "shares.dividend",
                JournalEntry.source_id == declaration.id,
            )
        ).scalar_one()

        lines = _journal_lines_for(entry)

        debits = sum(
            (Decimal(ln.debit or 0) for ln in lines),
            Decimal("0"),
        )
        credits = sum(
            (Decimal(ln.credit or 0) for ln in lines),
            Decimal("0"),
        )
        assert debits == credits == Decimal("100.00")


def _journal_lines_for(entry: JournalEntry) -> list[JournalLine]:
    """Return the lines of ``entry``, whatever the FK column is called.

    Prefers the ORM relationship if it exists; otherwise finds the
    column on ``JournalLine`` whose foreign key targets
    ``journal_entries.id`` and filters on it.
    """
    # Relationship path — cheapest and most likely to exist.
    if hasattr(entry, "lines"):
        rel = entry.lines
        # An InstrumentedList; both `list(rel)` and iteration work.
        if rel is not None:
            return list(rel)

    # Introspection path — find the FK column.
    target = JournalEntry.__table__.name
    fk_cols = [
        col
        for col in JournalLine.__table__.columns
        if any(fk.target_fullname == f"{target}.id" for fk in col.foreign_keys)
    ]
    if not fk_cols:
        raise RuntimeError(
            "Cannot find the FK column on JournalLine pointing at "
            "journal_entries.id. Paste the JournalLine model so "
            "this helper can be replaced with a direct filter."
        )

    stmt = select(JournalLine).where(
        fk_cols[0] == entry.id,
    )
    return list(db.session.execute(stmt).scalars().all())


# ---------------------------------------------------------------------------
# Ledger snapshot
# ---------------------------------------------------------------------------


def test_holdings_reconstructed_from_ledger(tenant_model):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model.id)
        m = _make_member(tenant_model.id, "M001")
        a = _make_account(tenant_model.id, m.id, product.id)

        _add_txn(tenant_model.id, a.id, "purchase", 5, datetime(2026, 1, 10, tzinfo=UTC))
        _add_txn(tenant_model.id, a.id, "purchase", 3, datetime(2026, 2, 15, tzinfo=UTC))
        _add_txn(tenant_model.id, a.id, "redeem", 2, datetime(2026, 3, 10, tzinfo=UTC))

        declaration = declare_and_allocate(
            total_amount=Decimal("60.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()
        assert declaration.allocations[0].shares_at_ex_date == 6
        assert declaration.total_shares == 6


def test_redemption_after_ex_date_does_not_reduce_entitlement(
    tenant_model,
):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model.id)
        m = _make_member(tenant_model.id, "M001")
        a = _make_account(tenant_model.id, m.id, product.id)

        _add_txn(tenant_model.id, a.id, "purchase", 10, datetime(2026, 1, 15, tzinfo=UTC))
        _add_txn(tenant_model.id, a.id, "redeem", 10, datetime(2026, 4, 1, tzinfo=UTC))

        declaration = declare_and_allocate(
            total_amount=Decimal("100.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()
        assert declaration.allocations[0].shares_at_ex_date == 10


def test_transfers_affect_snapshot(tenant_model):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model.id)
        m1 = _make_member(tenant_model.id, "M001")
        m2 = _make_member(tenant_model.id, "M002")
        a1 = _make_account(tenant_model.id, m1.id, product.id)
        a2 = _make_account(tenant_model.id, m2.id, product.id)

        _add_txn(tenant_model.id, a1.id, "purchase", 5, datetime(2026, 1, 15, tzinfo=UTC))
        _add_txn(tenant_model.id, a1.id, "transfer_out", 2, datetime(2026, 2, 1, tzinfo=UTC))
        _add_txn(tenant_model.id, a2.id, "transfer_in", 2, datetime(2026, 2, 1, tzinfo=UTC))

        declaration = declare_and_allocate(
            total_amount=Decimal("70.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()

        by_account = {a.share_account_id: a for a in declaration.allocations}
        assert by_account[a1.id].shares_at_ex_date == 3
        assert by_account[a2.id].shares_at_ex_date == 2
        assert declaration.total_shares == 5


def test_dividend_kind_is_not_counted_in_snapshot(tenant_model):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model.id)
        m = _make_member(tenant_model.id, "M001")
        a = _make_account(tenant_model.id, m.id, product.id)
        _add_txn(tenant_model.id, a.id, "purchase", 4, datetime(2026, 1, 15, tzinfo=UTC))
        _add_txn(tenant_model.id, a.id, "dividend", 100, datetime(2026, 2, 1, tzinfo=UTC))

        declaration = declare_and_allocate(
            total_amount=Decimal("40.00"),
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            declared_by_user_id=None,
        )
        db.session.commit()
        assert declaration.allocations[0].shares_at_ex_date == 4


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_future_ex_date_refused(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        future = date.today() + timedelta(days=30)
        with pytest.raises(DividendError) as ei:
            declare_and_allocate(
                total_amount=Decimal("100.00"),
                declared_on=date.today(),
                ex_date=future,
                declared_by_user_id=None,
            )
        assert ei.value.code == "ex_date_in_future"


def test_ex_date_before_declared_on_refused(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        with pytest.raises(DividendError) as ei:
            declare_and_allocate(
                total_amount=Decimal("100.00"),
                declared_on=date(2026, 3, 15),
                ex_date=date(2026, 3, 1),
                declared_by_user_id=None,
            )
        assert ei.value.code == "ex_date_before_declared_on"


def test_zero_total_refused(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        with pytest.raises(DividendError) as ei:
            declare_and_allocate(
                total_amount=Decimal("0"),
                declared_on=date(2026, 3, 1),
                ex_date=date(2026, 3, 15),
                declared_by_user_id=None,
            )
        assert ei.value.code == "invalid_amount"


def test_no_holders_refused(tenant_model):
    with tenant_context(tenant_model):
        with pytest.raises(DividendError) as ei:
            declare_and_allocate(
                total_amount=Decimal("100.00"),
                declared_on=date(2026, 3, 1),
                ex_date=date(2026, 3, 15),
                declared_by_user_id=None,
            )
        assert ei.value.code == "no_eligible_holders"


def test_refusal_leaves_no_rows(tenant_model):
    with tenant_context(tenant_model):
        _three_equal_holders(tenant_model.id)
        db.session.commit()

        with pytest.raises(DividendError):
            declare_and_allocate(
                total_amount=Decimal("0"),
                declared_on=date(2026, 3, 1),
                ex_date=date(2026, 3, 15),
                declared_by_user_id=None,
            )
        db.session.rollback()

        remaining = db.session.execute(select(DividendDeclaration)).scalars().all()
        assert remaining == []
