"""HTTP-level tests for the shares module (Part 5d).

Uses the same login-POST idiom established in
``test_savings_transactions.py`` for the HTTP client, because
session injection via ``session_transaction()`` sets the cookie for
``localhost``, not the tenant's subdomain.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.shares.services import (
    account_service,
    product_service,
    transaction_service,
)

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_shares(app):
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
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    """The `tenant` fixture returns a dict (state doc §4.6).

    Services and the RLS listener need the model. Reload and
    detach so a commit inside the test body does not expire the
    instance under our feet.
    """
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


@pytest.fixture
def http_client(app, tenant, seed_user):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    original_csrf = app.config.get("WTF_CSRF_ENABLED")
    app.config["WTF_CSRF_ENABLED"] = False

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    class _HostedClient:
        def __init__(self, client, host):
            self._client = client
            self._host = host

        def get(self, *args, **kwargs):
            kwargs.setdefault("headers", {})["Host"] = self._host
            return self._client.get(*args, **kwargs)

        def post(self, *args, **kwargs):
            kwargs.setdefault("headers", {})["Host"] = self._host
            return self._client.post(*args, **kwargs)

    try:
        yield _HostedClient(client, host)
    finally:
        if original_csrf is None:
            app.config.pop("WTF_CSRF_ENABLED", None)
        else:
            app.config["WTF_CSRF_ENABLED"] = original_csrf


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
            "first_name": "HTTP",
            "last_name": "Member",
            "phone": phone,
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch_id,
        },
    )
    db.session.execute(
        text("UPDATE members SET status = 'active' WHERE id = :mid"),
        {"mid": m.id},
    )
    db.session.flush()
    return m.id


def _setup_account(t, *, code="t_http_ord", minimum=5):
    b = _ensure_branch(t)
    m = _make_member(t, b)
    p = product_service.create_product(
        code=code,
        name="Ordinary Shares",
        par_value="10000.00",
        minimum_shares=minimum,
    )
    acct = account_service.get_or_create_account(
        member_id=m,
        product_id=p.id,
    )
    return acct


# ---------------------------------------------------------------------------
# Product pages
# ---------------------------------------------------------------------------


def test_product_list_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        product_service.create_product(
            code="t_ord",
            name="Ordinary",
            par_value="10000",
        )
        db.session.commit()

    resp = http_client.get("/shares/products")
    assert resp.status_code == 200
    assert b"Ordinary" in resp.data


def test_new_product_creates_and_redirects(
    app,
    tenant_model,
    http_client,
):
    with tenant_context(tenant_model):
        db.session.commit()

    resp = http_client.post(
        "/shares/products/new",
        data={
            "code": "founder",
            "name": "Founder Shares",
            "par_value": "50000.00",
            "minimum_shares": "10",
            "active": "y",
        },
    )
    assert resp.status_code == 302
    with tenant_context(tenant_model):
        p = product_service.get_product_by_code("founder")
        assert p.par_value == 50000


# ---------------------------------------------------------------------------
# Account pages
# ---------------------------------------------------------------------------


def test_account_detail_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        acct = _setup_account(tenant_model, code="t_http_ad")
        acct_id = acct.id
        db.session.commit()

    resp = http_client.get(f"/shares/accounts/{acct_id}")
    assert resp.status_code == 200
    assert b"Share account" in resp.data


def test_register_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        _setup_account(tenant_model, code="t_http_reg")
        db.session.commit()

    resp = http_client.get("/shares/register")
    assert resp.status_code == 200
    assert b"Share register" in resp.data


# ---------------------------------------------------------------------------
# Purchase
# ---------------------------------------------------------------------------


def test_purchase_page_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        acct = _setup_account(tenant_model, code="t_http_pur1")
        acct_id = acct.id
        db.session.commit()

    resp = http_client.get(f"/shares/accounts/{acct_id}/purchase")
    assert resp.status_code == 200
    assert b"Buy shares" in resp.data


def test_purchase_post_increments(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        acct = _setup_account(tenant_model, code="t_http_pur2")
        acct_id = acct.id
        db.session.commit()

    resp = http_client.post(
        f"/shares/accounts/{acct_id}/purchase",
        data={"shares": "10"},
    )
    assert resp.status_code == 302
    with tenant_context(tenant_model):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.shares_held == 10


# ---------------------------------------------------------------------------
# Redeem
# ---------------------------------------------------------------------------


def test_redeem_below_minimum_without_override_shows_refusal(
    app,
    tenant_model,
    http_client,
):
    """No override policy → refusal message, no state change."""
    with tenant_context(tenant_model):
        acct = _setup_account(
            tenant_model,
            code="t_http_rd1",
            minimum=5,
        )
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        acct_id = acct.id
        db.session.commit()

    resp = http_client.post(
        f"/shares/accounts/{acct_id}/redeem",
        data={"shares": "4"},
    )
    assert resp.status_code == 200
    assert b"minimum holding" in resp.data.lower()

    with tenant_context(tenant_model):
        assert account_service.get_account(acct_id).shares_held == 8


def test_redeem_above_minimum_posts(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        acct = _setup_account(
            tenant_model,
            code="t_http_rd2",
            minimum=5,
        )
        transaction_service.purchase(
            account_id=acct.id,
            shares=10,
            actor_id=None,
        )
        acct_id = acct.id
        db.session.commit()

    resp = http_client.post(
        f"/shares/accounts/{acct_id}/redeem",
        data={"shares": "3"},
    )
    assert resp.status_code == 302

    with tenant_context(tenant_model):
        assert account_service.get_account(acct_id).shares_held == 7


# ---------------------------------------------------------------------------
# Transfer
# ---------------------------------------------------------------------------


def test_transfer_page_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        acct = _setup_account(tenant_model, code="t_http_tr1")
        acct_id = acct.id
        db.session.commit()

    resp = http_client.get(f"/shares/accounts/{acct_id}/transfer")
    assert resp.status_code == 200
    assert b"Transfer shares" in resp.data
