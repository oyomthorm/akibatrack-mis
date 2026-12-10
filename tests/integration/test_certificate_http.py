"""HTTP tests for the certificate route (Phase 3 Part 6b)."""

from __future__ import annotations

from datetime import UTC, datetime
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
from app.tenants.identity.models import Role, User
from app.tenants.members.models import Member
from app.tenants.organization.models import Branch
from app.tenants.shares.models import (
    ShareAccount,
    ShareProduct,
)

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_certificates(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM share_transactions",
                    "DELETE FROM share_accounts",
                    "DELETE FROM share_products",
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
        "cert_admin",
        "tenant_admin",
        "pw-12345678",
    )
    return _hosted(app, tenant, "cert_admin", "pw-12345678")


@pytest.fixture
def teller_client(app, tenant, tenant_model):
    _create_user(
        tenant_model,
        "cert_teller",
        "teller",
        "pw-12345678",
    )
    return _hosted(app, tenant, "cert_teller", "pw-12345678")


# ---------------------------------------------------------------------------
# Model factories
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


def _seed_holder(
    tenant_model,
    shares: int,
    minimum_shares: int = 5,
) -> int:
    with tenant_context(tenant_model):
        product = ShareProduct(
            tenant_id=tenant_model.id,
            code="ORD",
            name="Ordinary Shares",
            par_value=Decimal("10000.00"),
            minimum_shares=minimum_shares,
            active=True,
        )
        db.session.add(product)
        db.session.flush()

        member = _make_member(tenant_model.id, "M001")

        account = ShareAccount(
            tenant_id=tenant_model.id,
            member_id=member.id,
            product_id=product.id,
            shares_held=shares,
            opened_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.session.add(account)
        db.session.commit()
        account_id = account.id  # capture before the context exits
    return account_id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_certificate_renders_for_eligible_holder(
    admin_client,
    tenant_model,
):
    account_id = _seed_holder(
        tenant_model,
        shares=10,
        minimum_shares=5,
    )
    resp = admin_client.get(
        f"/shares/accounts/{account_id}/certificate",
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Share Certificate" in body
    assert "Ordinary Shares" in body
    assert "100000.00" in body


def test_teller_can_render_certificate(teller_client, tenant_model):
    account_id = _seed_holder(
        tenant_model,
        shares=10,
        minimum_shares=5,
    )
    resp = teller_client.get(
        f"/shares/accounts/{account_id}/certificate",
    )
    assert resp.status_code == 200


def test_below_minimum_redirects_with_flash(
    admin_client,
    tenant_model,
):
    account_id = _seed_holder(
        tenant_model,
        shares=2,
        minimum_shares=5,
    )
    resp = admin_client.get(
        f"/shares/accounts/{account_id}/certificate",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert f"/shares/accounts/{account_id}" in resp.headers["Location"]


def test_missing_account_returns_404(admin_client):
    resp = admin_client.get("/shares/accounts/999999/certificate")
    assert resp.status_code == 404


def test_unauthenticated_request_redirects_to_login(
    client,
    tenant_model,
):
    account_id = _seed_holder(
        tenant_model,
        shares=10,
        minimum_shares=5,
    )
    resp = client.get(
        f"/shares/accounts/{account_id}/certificate",
        headers={"Host": f"{tenant_model.slug}.localhost"},
    )
    assert resp.status_code in (302, 401)
