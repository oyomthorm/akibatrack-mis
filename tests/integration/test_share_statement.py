"""Share statement service and route (Part 9)."""

from __future__ import annotations

from datetime import UTC, date, datetime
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
)

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import Member
from app.tenants.organization.models import Branch
from app.tenants.shares.models import (
    DividendAllocation,
    DividendDeclaration,
    ShareAccount,
    ShareProduct,
    ShareTransaction,
)
from app.tenants.shares.services import statement_service


@pytest.fixture(autouse=True)
def _clean_statement(app):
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
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        finally:
            conn.close()
        clear_all()

    _wipe()
    yield
    _wipe()


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


def _fill_required(model, base: dict) -> dict:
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


def _ensure_branch(tenant_id: int) -> Branch:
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
    branch = _ensure_branch(tenant_id)
    base = {"tenant_id": tenant_id, "branch_id": branch.id}
    for name in (
        "member_no",
        "member_number",
        "membership_number",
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


def _make_account(
    tenant_id: int,
    with_activity: bool = True,
) -> ShareAccount:
    product = ShareProduct(
        tenant_id=tenant_id,
        code="ORD",
        name="Ordinary Shares",
        par_value=Decimal("10000.00"),
        minimum_shares=5,
        active=True,
    )
    db.session.add(product)
    db.session.flush()

    member = _make_member(tenant_id, "M001")
    account = ShareAccount(
        tenant_id=tenant_id,
        member_id=member.id,
        product_id=product.id,
        shares_held=10,
        opened_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db.session.add(account)
    db.session.flush()

    if with_activity:
        db.session.add(
            ShareTransaction(
                tenant_id=tenant_id,
                account_id=account.id,
                kind="purchase",
                shares=10,
                amount=Decimal("100000.00"),
                posted_at=datetime(2026, 1, 15, tzinfo=UTC),
            )
        )
        db.session.add(
            ShareTransaction(
                tenant_id=tenant_id,
                account_id=account.id,
                kind="transfer_in",
                shares=5,
                amount=Decimal("50000.00"),
                posted_at=datetime(2026, 2, 10, tzinfo=UTC),
            )
        )
        db.session.add(
            ShareTransaction(
                tenant_id=tenant_id,
                account_id=account.id,
                kind="redeem",
                shares=5,
                amount=Decimal("50000.00"),
                posted_at=datetime(2026, 3, 10, tzinfo=UTC),
            )
        )
        declaration = DividendDeclaration(
            tenant_id=tenant_id,
            declared_on=date(2026, 3, 1),
            ex_date=date(2026, 3, 15),
            total_amount=Decimal("100.00"),
            total_shares=15,
            rate_per_share=Decimal("6.666667"),
            status="allocated",
        )
        db.session.add(declaration)
        db.session.flush()
        db.session.add(
            DividendAllocation(
                tenant_id=tenant_id,
                declaration_id=declaration.id,
                share_account_id=account.id,
                member_id=member.id,
                shares_at_ex_date=15,
                amount=Decimal("100.00"),
            )
        )
        db.session.flush()

    return account


def test_statement_with_no_activity(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(
            tenant_model.id,
            with_activity=False,
        )
        ctx = statement_service.statement_context(account=account)
        assert ctx["entries"] == []


def test_statement_lists_share_transactions(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        ctx = statement_service.statement_context(account=account)
        kinds = [e["kind"] for e in ctx["entries"]]
        assert kinds.count("purchase") == 1
        assert kinds.count("redeem") == 1
        assert kinds.count("transfer_in") == 1
        assert kinds.count("dividend") == 1


def test_statement_entries_chronological(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        ctx = statement_service.statement_context(account=account)
        dates = [e["date"] for e in ctx["entries"]]
        assert dates == sorted(dates)


def test_statement_holdings_summary(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        ctx = statement_service.statement_context(account=account)
        assert ctx["shares_held"] == 10
        assert ctx["par_value"] == Decimal("10000.00")
        assert ctx["total_value"] == Decimal("100000.00")


def test_statement_dividend_total(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        ctx = statement_service.statement_context(account=account)
        assert ctx["total_dividends"] == Decimal("100.00")


def test_statement_date_range_filters(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        ctx = statement_service.statement_context(
            account=account,
            start=date(2026, 1, 1),
            end=date(2026, 2, 28),
        )
        kinds = [e["kind"] for e in ctx["entries"]]
        assert kinds.count("purchase") == 1
        assert kinds.count("transfer_in") == 1
        assert kinds.count("redeem") == 0


def test_statement_service_does_not_write(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account(tenant_model.id)
        before = db.session.execute(db.select(ShareTransaction)).scalars().all()
        statement_service.statement_context(account=account)
        after = db.session.execute(db.select(ShareTransaction)).scalars().all()
        assert len(before) == len(after)
