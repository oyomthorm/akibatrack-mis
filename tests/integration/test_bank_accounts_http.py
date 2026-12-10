"""HTTP-level tests for /bank/accounts CRUD (ADR-0045 Part 5).

Uses admin_client (promoted to tenant_admin) for write routes because
bank.accounts.manage is granted to tenant_admin and accountant only -
NOT manager (which http_client seeds). Read routes work for both roles.

Complements test_bank_gl_codes.py (service-level exit criterion) by
exercising the HTTP stack: blueprint gate (bank.reconcile), write gate
(bank.accounts.manage), form validation, flash-error rendering.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.conftest import use_tenant
from app.core.tenancy.context import set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.bank.services.bank_account_service import BankAccountService


@pytest.fixture()
def admin_client(app, tenant, seed_user):
    """Logged-in test client whose user is promoted to tenant_admin.

    Copied from tests/integration/test_period_close.py - same pattern.
    The seed_user fixture is a manager, which lacks bank.accounts.manage;
    promoting to tenant_admin grants both bank gates.
    """
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        admin_role = Role.query.filter_by(
            name="tenant_admin",
            tenant_id=None,
        ).first()
        assert admin_role is not None, "tenant_admin role not seeded"
        u = db.session.get(User, seed_user["id"])
        u.role_id = admin_role.id
        db.session.commit()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    raw_client = app.test_client()
    login = raw_client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    assert login.status_code in (302, 303)

    class _Hosted:
        def __init__(self, c, h):
            self._c = c
            self._h = h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(raw_client, host)


@pytest.fixture()
def fresh_account(app, tenant):
    """Create a bank account at a fresh 10XX code; delete after test."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        used = set(
            db.session.execute(
                text(
                    "SELECT code FROM gl_accounts "
                    "WHERE tenant_id = :t AND code ~ '^10[0-9][0-9]$'"
                ),
                {"t": tenant["id"]},
            )
            .scalars()
            .all()
        )
        code = next(str(n) for n in range(1014, 1100) if str(n) not in used)
        acct = BankAccountService.create(
            bank_name="HTTP Fresh Bank",
            account_number="HTTP001",
            gl_code=code,
            user=None,
        )
        db.session.commit()
        info = {"id": acct.id, "gl_code": code}

    yield info

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(
            text("DELETE FROM bank_accounts WHERE id = :i"),
            {"i": info["id"]},
        )
        db.session.execute(
            text("DELETE FROM gl_accounts WHERE tenant_id = :t AND code = :c"),
            {"t": tenant["id"], "c": info["gl_code"]},
        )
        db.session.commit()


@pytest.fixture()
def manager_client(app, tenant, seed_user):
    """Manager-role client.

    admin_client promotes seed_user to tenant_admin in this file; the
    promotion leaks into subsequent tests if the seed_user row is
    reused. This fixture explicitly demotes to manager to isolate the
    403 assertions from admin tests' side effects.
    """
    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        mgr_role = Role.query.filter_by(name="manager", tenant_id=None).first()
        assert mgr_role is not None, "manager role not seeded"
        u = db.session.get(User, seed_user["id"])
        u.role_id = mgr_role.id
        db.session.commit()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    raw_client = app.test_client()
    login = raw_client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    assert login.status_code in (302, 303)

    class _Hosted:
        def __init__(self, c, h):
            self._c = c
            self._h = h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(raw_client, host)


# ---------------------------------------------------------------------------
# Read routes - bank.reconcile gate (both roles can view)
# ---------------------------------------------------------------------------


def test_list_renders_for_manager(http_client):
    resp = http_client.get("/bank/accounts")
    assert resp.status_code == 200
    assert b"Bank accounts" in resp.data


def test_list_renders_for_admin(admin_client):
    resp = admin_client.get("/bank/accounts")
    assert resp.status_code == 200


def test_detail_renders_for_manager(fresh_account, http_client):
    resp = http_client.get(f"/bank/accounts/{fresh_account['id']}")
    assert resp.status_code == 200
    assert b"HTTP Fresh Bank" in resp.data


# ---------------------------------------------------------------------------
# Write routes - bank.accounts.manage gate (admin only)
# ---------------------------------------------------------------------------


def test_new_form_403_for_manager(manager_client):
    resp = manager_client.get("/bank/accounts/new")
    assert resp.status_code == 403


def test_new_form_renders_for_admin(admin_client):
    resp = admin_client.get("/bank/accounts/new")
    assert resp.status_code == 200
    assert b'name="bank_name"' in resp.data
    assert b'name="gl_code"' in resp.data


def test_edit_form_403_for_manager(fresh_account, manager_client):
    resp = manager_client.get(f"/bank/accounts/{fresh_account['id']}/edit")
    assert resp.status_code == 403


def test_edit_form_renders_for_admin(fresh_account, admin_client):
    resp = admin_client.get(f"/bank/accounts/{fresh_account['id']}/edit")
    assert resp.status_code == 200
    assert b"HTTP Fresh Bank" in resp.data


def test_deactivate_403_for_manager(fresh_account, manager_client):
    resp = manager_client.post(f"/bank/accounts/{fresh_account['id']}/deactivate")
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Create POST
# ---------------------------------------------------------------------------


def test_create_post_creates_and_redirects(app, admin_client, tenant):
    try:
        resp = admin_client.post(
            "/bank/accounts/new",
            data={
                "bank_name": "HTTP Create Test",
                "account_number": "HTTPC001",
                "account_type": "current",
                "currency": "UGX",
                "gl_code": "1055",
                "opening_balance": "0.00",
            },
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), (
            f"create POST failed - {resp.status_code}, " f"body: {resp.data[:500]!r}"
        )
        with app.app_context():
            t = db.session.get(Tenant, tenant["id"])
            set_tenant(t)
            n = db.session.execute(
                text(
                    "SELECT COUNT(*) FROM bank_accounts "
                    "WHERE tenant_id = :t AND bank_name = 'HTTP Create Test'"
                ),
                {"t": tenant["id"]},
            ).scalar()
            assert n == 1
    finally:
        with app.app_context():
            t = db.session.get(Tenant, tenant["id"])
            set_tenant(t)
            db.session.execute(
                text(
                    "DELETE FROM bank_accounts "
                    "WHERE tenant_id = :t AND bank_name = 'HTTP Create Test'"
                ),
                {"t": tenant["id"]},
            )
            db.session.execute(
                text("DELETE FROM gl_accounts " "WHERE tenant_id = :t AND code = '1055'"),
                {"t": tenant["id"]},
            )
            db.session.commit()


def test_create_post_rejects_duplicate_gl(app, admin_client, tenant):
    """Create first at 1010, then attempt duplicate at same GL."""

    def _cleanup():
        with app.app_context():
            t = db.session.get(Tenant, tenant["id"])
            set_tenant(t)
            db.session.execute(
                text(
                    "DELETE FROM bank_accounts "
                    "WHERE tenant_id = :t AND bank_name IN "
                    "('Dupe First', 'Dupe Attempt')"
                ),
                {"t": tenant["id"]},
            )
            db.session.commit()

    _cleanup()  # defensive: remove any leftover from prior runs

    try:
        resp1 = admin_client.post(
            "/bank/accounts/new",
            data={
                "bank_name": "Dupe First",
                "account_number": "DUPE000",
                "account_type": "current",
                "currency": "UGX",
                "gl_code": "1010",
                "opening_balance": "0.00",
            },
            follow_redirects=False,
        )
        assert resp1.status_code in (302, 303), (
            f"first create failed - {resp1.status_code}, " f"body: {resp1.data[:500]!r}"
        )

        resp2 = admin_client.post(
            "/bank/accounts/new",
            data={
                "bank_name": "Dupe Attempt",
                "account_number": "DUPE001",
                "account_type": "current",
                "currency": "UGX",
                "gl_code": "1010",
                "opening_balance": "0.00",
            },
            follow_redirects=True,
        )
        assert resp2.status_code == 200
        assert b"code_in_use" in resp2.data
    finally:
        _cleanup()


def test_create_post_rejects_reserved_code(admin_client):
    resp = admin_client.post(
        "/bank/accounts/new",
        data={
            "bank_name": "Reserved Attempt",
            "account_number": "RES001",
            "account_type": "current",
            "currency": "UGX",
            "gl_code": "1000",
            "opening_balance": "0.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"invalid_gl_code" in resp.data


# ---------------------------------------------------------------------------
# Edit POST
# ---------------------------------------------------------------------------


def test_edit_post_updates_fields(app, fresh_account, admin_client, tenant):
    resp = admin_client.post(
        f"/bank/accounts/{fresh_account['id']}/edit",
        data={
            "bank_name": "HTTP Fresh Bank Renamed",
            "account_number": "HTTP001-EDIT",
            "account_type": "savings",
            "currency": "KES",
            "gl_code": fresh_account["gl_code"],
            "opening_balance": "0.00",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), (
        f"edit POST failed - {resp.status_code}, " f"body: {resp.data[:500]!r}"
    )
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        row = db.session.execute(
            text("SELECT bank_name, currency, account_type FROM bank_accounts " "WHERE id = :i"),
            {"i": fresh_account["id"]},
        ).fetchone()
        assert row is not None
        assert row.bank_name == "HTTP Fresh Bank Renamed"
        assert row.currency == "KES"
        assert row.account_type == "savings"


# ---------------------------------------------------------------------------
# Deactivate / reactivate
# ---------------------------------------------------------------------------


def test_deactivate_post_flips_status(app, fresh_account, admin_client, tenant):
    resp = admin_client.post(
        f"/bank/accounts/{fresh_account['id']}/deactivate",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        active = db.session.execute(
            text("SELECT active FROM bank_accounts WHERE id = :i"),
            {"i": fresh_account["id"]},
        ).scalar()
        assert active is False


def test_reactivate_post_flips_status(app, fresh_account, admin_client, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(
            text("UPDATE bank_accounts SET active = FALSE WHERE id = :i"),
            {"i": fresh_account["id"]},
        )
        db.session.commit()

    resp = admin_client.post(
        f"/bank/accounts/{fresh_account['id']}/reactivate",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        active = db.session.execute(
            text("SELECT active FROM bank_accounts WHERE id = :i"),
            {"i": fresh_account["id"]},
        ).scalar()
        assert active is True
