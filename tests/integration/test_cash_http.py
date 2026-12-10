"""HTTP tests for the cash module (Part 7c).

Uses the same login-POST client idiom as ``test_savings_transactions.py``
and ``test_shares_http.py`` — session injection via ``session_transaction``
sets the cookie for ``localhost``, not the tenant's subdomain.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.cash.services import session_service
from app.tenants.identity.models import Role, User
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_cash(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM cash_movements",
                    "DELETE FROM cash_sessions",
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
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


@pytest.fixture
def cash_teller(app, tenant):
    with tenant_context(Tenant.query.filter_by(slug=tenant["slug"]).one()):
        role = Role.query.filter_by(
            name="teller",
            tenant_id=None,
        ).first()
        u = User.query.filter_by(
            tenant_id=tenant["id"],
            username="http_teller",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="http_teller",
                email="http_teller@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("teller-password-1")
            db.session.add(u)
            db.session.flush()
        return {
            "id": u.id,
            "username": "http_teller",
            "password": "teller-password-1",
        }


@pytest.fixture
def http_client(app, tenant, cash_teller):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    original_csrf = app.config.get("WTF_CSRF_ENABLED")
    app.config["WTF_CSRF_ENABLED"] = False

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={
            "username": cash_teller["username"],
            "password": cash_teller["password"],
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


# ---------------------------------------------------------------------------
# List and detail
# ---------------------------------------------------------------------------


def test_sessions_list_renders(app, tenant_model, http_client):
    resp = http_client.get("/cash/sessions")
    assert resp.status_code == 200
    assert b"Cash sessions" in resp.data


def test_open_session_page_renders(app, tenant_model, http_client):
    with tenant_context(tenant_model):
        _ensure_branch(tenant_model)
        db.session.commit()

    resp = http_client.get("/cash/sessions/new")
    assert resp.status_code == 200
    assert b"Open cash session" in resp.data


def test_open_session_post_creates(app, tenant_model, http_client, cash_teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        db.session.commit()

    resp = http_client.post(
        "/cash/sessions/new",
        data={
            "branch_id": str(branch_id),
            "opening_amount": "500000.00",
            "d_50000": "10",
            "d_20000": "0",
            "d_10000": "0",
            "d_5000": "0",
            "d_2000": "0",
            "d_1000": "0",
            "d_500": "0",
            "d_200": "0",
            "d_100": "0",
        },
    )
    assert resp.status_code == 302

    with tenant_context(tenant_model):
        s = session_service.get_open_session_for_teller(cash_teller["id"])
        assert s is not None
        assert s.opening_amount == Decimal("500000.00")


def test_session_detail_renders_open(app, tenant_model, http_client, cash_teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=cash_teller["id"],
            branch_id=branch_id,
            opening_amount="1000.00",
        )
        sid = s.id
        db.session.commit()

    resp = http_client.get(f"/cash/sessions/{sid}")
    assert resp.status_code == 200
    assert b"Session" in resp.data
    assert b"Record movement" in resp.data


# ---------------------------------------------------------------------------
# Movements
# ---------------------------------------------------------------------------


def test_movement_form_renders(app, tenant_model, http_client, cash_teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=cash_teller["id"],
            branch_id=branch_id,
            opening_amount="1000.00",
        )
        sid = s.id
        db.session.commit()

    resp = http_client.get(f"/cash/sessions/{sid}/movements/new")
    assert resp.status_code == 200
    assert b"Record movement" in resp.data


def test_movement_post_records_in(app, tenant_model, http_client, cash_teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=cash_teller["id"],
            branch_id=branch_id,
            opening_amount="1000.00",
        )
        sid = s.id
        db.session.commit()

    resp = http_client.post(
        f"/cash/sessions/{sid}/movements/new",
        data={"kind": "in", "amount": "100.00", "notes": "test"},
    )
    assert resp.status_code == 302

    with tenant_context(tenant_model):
        from app.tenants.cash.services import movement_service

        assert movement_service.movements_total(
            session_id=sid,
            kind="in",
        ) == Decimal("100.00")


# ---------------------------------------------------------------------------
# Close
# ---------------------------------------------------------------------------


def test_close_zero_variance_through_http(
    app,
    tenant_model,
    http_client,
    cash_teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=cash_teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        sid = s.id
        db.session.commit()

    resp = http_client.post(
        f"/cash/sessions/{sid}/close",
        data={
            "closing_amount": "500000.00",
            "variance_reason": "",
            "d_50000": "10",
            "d_20000": "0",
            "d_10000": "0",
            "d_5000": "0",
            "d_2000": "0",
            "d_1000": "0",
            "d_500": "0",
            "d_200": "0",
            "d_100": "0",
        },
    )
    assert resp.status_code == 302

    with tenant_context(tenant_model):
        s = session_service.get_session(sid)
        assert s.status == "closed"
        assert s.variance == Decimal("0.00")


def test_close_variance_no_reason_refused(
    app,
    tenant_model,
    http_client,
    cash_teller,
):
    """A close with a non-zero variance and no reason is refused.

    Asserts on session state — the session remains open and no
    closing fields are written. The flash message is cosmetic.
    """
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=cash_teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        sid = s.id
        db.session.commit()

    resp = http_client.post(
        f"/cash/sessions/{sid}/close",
        data={
            "closing_amount": "499500.00",
            "variance_reason": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with tenant_context(tenant_model):
        s = session_service.get_session(sid)
        assert s.status == "open"
        assert s.closed_at is None
        assert s.closing_amount is None
        assert s.variance is None
