"""HTTP-level integration tests for period close (ADR-0044 §D13).

Uses the `http_client` fixture (logged-in, tenant-host bound).
Verifies:
  - List page renders empty state
  - Close month via POST creates a closed period (no entry)
  - Close year via POST creates a closed period + closing entry
  - Reopen via POST clears close fields and reverses the entry
  - Reopen form rejects too-short reason
"""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.tenants.accounting.models import AccountingPeriod, JournalEntry


@pytest.fixture()
def admin_client(app, tenant, seed_user):
    """A logged-in test client whose user is promoted to tenant_admin.

    `period.close` and `period.reopen` are granted only to tenant_admin
    and accountant (ADR-0044 §D11). The shared `seed_user` fixture is a
    `manager`, which deliberately lacks both — unlike
    `journal.adjustment.*`, which manager holds. So this test file needs
    its own client with a promoted role.
    """
    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.models import Tenant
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

    # Now mirror the http_client fixture's login flow.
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
    assert login.status_code in (302, 303), (
        f"admin login failed: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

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


def _close_with_approval(app, client, tenant, *, data):
    """Two-step period close with a distinct approver.

    Step 1: submit period details only. Route re-renders with
    ``approval_required=True`` (no close happens).

    Step 2: same details + ``accountant`` credentials. The
    ``accountant`` role holds ``period.close`` (rbac.py
    _PHASE5_PERIOD_PERMISSIONS) and is distinct from the
    ``tenant_admin`` initiator, so validate_approver succeeds and
    the route closes the period with ``approver_id`` set.

    Returns the step-2 response (usually 302 to /periods).
    """
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    approver_username = "close_approver"
    approver_password = "test-password-1"

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            role = Role.query.filter_by(
                name="accountant",
                tenant_id=None,
            ).first()
            assert role is not None, "accountant role not seeded"
            u = User.query.filter_by(
                tenant_id=tenant["id"],
                username=approver_username,
            ).first()
            if u is None:
                u = User(
                    tenant_id=tenant["id"],
                    username=approver_username,
                    email=f"{approver_username}@acme.ug",
                    role_id=role.id,
                    active=True,
                )
                u.set_password(approver_password)
                db.session.add(u)
            else:
                u.active = True
                u.deleted_at = None
                u.role_id = role.id
                u.set_password(approver_password)
            db.session.commit()
        finally:
            clear_tenant()

    # Step 1: period details only -> re-render, no close.
    client.post(
        "/accounting/periods/close",
        data=dict(data),
        follow_redirects=False,
    )

    # Step 2: same details + approver credentials -> close.
    data2 = dict(data)
    data2["approver_username"] = approver_username
    data2["approver_password"] = approver_password
    data2["approval_reason"] = "Test approval"
    return client.post(
        "/accounting/periods/close",
        data=data2,
        follow_redirects=False,
    )


def test_periods_list_renders_empty(app, admin_client, tenant):
    resp = admin_client.get("/accounting/periods")
    assert resp.status_code == 200, resp.data[:300]
    assert b"No periods have been closed yet" in resp.data


def test_close_month_via_post_creates_period(app, admin_client, tenant):
    resp = _close_with_approval(
        app,
        admin_client,
        tenant,
        data={"period_type": "month", "year": "2026", "month": "3"},
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    with app.app_context():
        p = AccountingPeriod.query.filter_by(
            tenant_id=tenant["id"],
            period_type="month",
            start_date=date(2026, 3, 1),
        ).first()
        assert p is not None
        assert p.status == "closed"
        assert p.closing_entry_id is None


def test_close_year_via_post_creates_entry(app, admin_client, tenant):
    from app.tenants.accounting.services.gl_service import GLService

    with app.app_context():
        from app.core.tenancy.context import tenant_context
        from app.platform.tenants.models import Tenant as TenantModel

        t = db.session.get(TenantModel, tenant["id"])
        with tenant_context(t):
            GLService.post(
                source_kind="test.income",
                source_id=None,
                posting_date=date(2026, 3, 15),
                lines=[
                    {"code": "1010", "debit": "100", "credit": "0"},
                    {"code": "4000", "debit": "0", "credit": "100"},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()

    resp = _close_with_approval(
        app,
        admin_client,
        tenant,
        data={"period_type": "year", "year": "2026", "month": "1"},
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    with app.app_context():
        p = AccountingPeriod.query.filter_by(
            tenant_id=tenant["id"],
            period_type="year",
            start_date=date(2026, 1, 1),
        ).first()
        assert p is not None
        assert p.status == "closed"
        assert p.closing_entry_id is not None
        entry = db.session.get(JournalEntry, p.closing_entry_id)
        assert entry.source_kind == "period.close"


def test_reopen_via_post_reverses_entry(app, admin_client, tenant):
    from app.tenants.accounting.services.gl_service import GLService

    with app.app_context():
        from app.core.tenancy.context import tenant_context
        from app.platform.tenants.models import Tenant as TenantModel

        t = db.session.get(TenantModel, tenant["id"])
        with tenant_context(t):
            GLService.post(
                source_kind="test.income",
                source_id=None,
                posting_date=date(2025, 3, 15),
                lines=[
                    {"code": "1010", "debit": "50", "credit": "0"},
                    {"code": "4000", "debit": "0", "credit": "50"},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()

    _close_with_approval(
        app,
        admin_client,
        tenant,
        data={"period_type": "year", "year": "2025", "month": "1"},
    )
    with app.app_context():
        p = AccountingPeriod.query.filter_by(
            tenant_id=tenant["id"],
            period_type="year",
            start_date=date(2025, 1, 1),
        ).first()
        pid = p.id
        entry_id = p.closing_entry_id
        assert entry_id is not None

    resp = admin_client.post(
        f"/accounting/periods/{pid}/reopen",
        data={"reason": "Need to amend December bank fees before year-end filing"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    with app.app_context():
        p = db.session.get(AccountingPeriod, pid)
        assert p.status == "open"
        assert p.closing_entry_id is None
        entry = db.session.get(JournalEntry, entry_id)
        assert entry.reversed_by_entry_id is not None


def test_reopen_form_rejects_short_reason(app, admin_client, tenant):
    _close_with_approval(
        app,
        admin_client,
        tenant,
        data={"period_type": "month", "year": "2026", "month": "9"},
    )
    with app.app_context():
        p = AccountingPeriod.query.filter_by(
            tenant_id=tenant["id"],
            period_type="month",
            start_date=date(2026, 9, 1),
        ).first()
        pid = p.id
    resp = admin_client.post(
        f"/accounting/periods/{pid}/reopen",
        data={"reason": "oops"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        p = db.session.get(AccountingPeriod, pid)
        assert p.status == "closed"
