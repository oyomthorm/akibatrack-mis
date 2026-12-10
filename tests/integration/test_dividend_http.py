"""HTTP tests for the dividend routes (Phase 3 Part 6a)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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
from app.tenants.identity.models import Role, User
from app.tenants.members.models import Member
from app.tenants.organization.models import Branch
from app.tenants.shares.models import (
    DividendAllocation,
    DividendDeclaration,
    ShareAccount,
    ShareProduct,
    ShareTransaction,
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


def _hosted(app, tenant, username, password):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed for {username}: " f"{login.status_code} {login.headers.get('Location')!r}"
    )

    class _HostedClient:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _HostedClient(client, host)


def _create_user(tenant_model, username, role_name, password):
    """Get-or-create. Safe against a wipe that did not run."""
    with tenant_context(tenant_model):
        existing = User.query.filter_by(
            tenant_id=tenant_model.id,
            username=username,
        ).first()
        if existing is not None:
            existing.set_password(password)
            existing.active = True
            existing.deleted_at = None
            existing.failed_logins = 0
            existing.locked_until = None
            db.session.commit()
            db.session.expunge(existing)
            return existing

        role = Role.query.filter_by(
            name=role_name,
            tenant_id=None,
        ).first()
        if role is None:
            role = Role(name=role_name, tenant_id=None)
            db.session.add(role)
            db.session.flush()

        u = User(
            tenant_id=tenant_model.id,
            username=username,
            email=f"{username}@example.test",
            role_id=role.id,
            active=True,
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        db.session.expunge(u)
    return u


@pytest.fixture
def admin_client(app, tenant, tenant_model):
    _create_user(
        tenant_model,
        "dividend_admin",
        "tenant_admin",
        "pw-12345678",
    )
    return _hosted(app, tenant, "dividend_admin", "pw-12345678")


@pytest.fixture
def teller_client(app, tenant, tenant_model):
    _create_user(
        tenant_model,
        "dividend_teller",
        "teller",
        "pw-12345678",
    )
    return _hosted(app, tenant, "dividend_teller", "pw-12345678")


# ---------------------------------------------------------------------------
# Model factories (same as test_dividend_service.py)
# ---------------------------------------------------------------------------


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


def _seed_holder(tenant_model, number: str = "M001"):
    with tenant_context(tenant_model):
        product = ShareProduct(
            tenant_id=tenant_model.id,
            code="ORD",
            name="Ordinary",
            par_value=Decimal("10000.00"),
            minimum_shares=0,
            active=True,
        )
        db.session.add(product)
        db.session.flush()

        member = _make_member(tenant_model.id, number)

        account = ShareAccount(
            tenant_id=tenant_model.id,
            member_id=member.id,
            product_id=product.id,
            shares_held=0,
            opened_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.add(account)
        db.session.flush()

        db.session.add(
            ShareTransaction(
                tenant_id=tenant_model.id,
                account_id=account.id,
                kind="purchase",
                shares=10,
                amount=Decimal("100000.00"),
                posted_at=datetime(2026, 1, 15, tzinfo=UTC),
            )
        )
        db.session.commit()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_dividends_list_as_admin(admin_client):
    resp = admin_client.get("/shares/dividends")
    assert resp.status_code == 200


def test_new_dividend_form_renders(admin_client):
    resp = admin_client.get("/shares/dividends/new")
    assert resp.status_code == 200


def test_declare_via_post_creates_rows(admin_client, tenant_model):
    _seed_holder(tenant_model)

    resp = admin_client.post(
        "/shares/dividends/new",
        data={
            "declared_on": "2026-03-01",
            "ex_date": "2026-03-15",
            "total_amount": "100.00",
            "notes": "Part 6a test",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.get_data(as_text=True)[:400]
    assert "/shares/dividends/" in resp.headers["Location"]

    declarations = db.session.execute(select(DividendDeclaration)).scalars().all()
    assert len(declarations) == 1
    assert declarations[0].total_amount == Decimal("100.00")

    allocations = db.session.execute(select(DividendAllocation)).scalars().all()
    assert len(allocations) == 1
    assert allocations[0].amount == Decimal("100.00")


def test_teller_cannot_declare(teller_client):
    before = db.session.execute(select(DividendDeclaration)).scalars().all()
    before_ids = {d.id for d in before}

    resp = teller_client.post(
        "/shares/dividends/new",
        data={
            "declared_on": "2026-03-01",
            "ex_date": "2026-03-15",
            "total_amount": "100.00",
        },
    )
    assert resp.status_code == 403

    after = db.session.execute(select(DividendDeclaration)).scalars().all()
    after_ids = {d.id for d in after}

    assert after_ids == before_ids


def test_future_ex_date_rejected_with_flash(
    admin_client,
    tenant_model,
):
    _seed_holder(tenant_model)

    future = (date.today() + timedelta(days=30)).isoformat()
    resp = admin_client.post(
        "/shares/dividends/new",
        data={
            "declared_on": date.today().isoformat(),
            "ex_date": future,
            "total_amount": "100.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "ex-date cannot be in the future" in body

    remaining = db.session.execute(select(DividendDeclaration)).scalars().all()
    assert remaining == []
