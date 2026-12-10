"""GET /governance/mode ? first render of mode.html (Gate 3d).

Uses a promoted tenant_admin client because the change form is only
rendered for users holding `governance.manage`. Fixture pattern copied
verbatim from tests/integration/test_sod_critical_paths.py:36-78
(_Hosted wrapper injects the tenant-subdomain Host header on every
request).
"""

from __future__ import annotations

import pytest

from app.extensions import db


@pytest.fixture()
def admin_client(app, tenant, seed_user):
    """Promoted-role client (tenant_admin) with tenant-Host wrapper."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            role = Role.query.filter_by(
                name="tenant_admin",
                tenant_id=None,
            ).first()
            assert role is not None, "tenant_admin role not seeded"
            u = db.session.get(User, seed_user["id"])
            u.role_id = role.id
            db.session.commit()
        finally:
            clear_tenant()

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
    assert login.status_code in (302, 303), login.data[:300]

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(raw_client, host)


def test_governance_mode_get_renders(admin_client):
    resp = admin_client.get("/governance/mode")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "SOD Operating Mode" in body
    assert ("LIMITED" in body) or ("FULL" in body)
    assert 'name="csrf_token"' in body
    assert 'action="/governance/mode/change"' in body
    assert 'value="LIMITED"' in body
    assert 'value="FULL"' in body


# =========================================================================
# POST /governance/mode/change
# =========================================================================


def _mode(app, tenant_id):
    """Read the tenant's current sod_operating_mode under tenant context."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant, TenantConfig

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            cfg = db.session.query(TenantConfig).filter(TenantConfig.tenant_id == tenant_id).one()
            return (cfg.settings or {}).get("sod_operating_mode", "LIMITED")
        finally:
            clear_tenant()


def test_governance_mode_change_commits(app, admin_client, tenant):
    """POST with valid target flips mode and persists the change."""
    prior = _mode(app, tenant["id"])
    target = "FULL" if prior == "LIMITED" else "LIMITED"

    resp = admin_client.post(
        "/governance/mode/change",
        data={"mode": target},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _mode(app, tenant["id"]) == target


def test_governance_mode_change_unchanged_is_noop(app, admin_client, tenant):
    """POST with current mode returns success but leaves state unchanged."""
    prior = _mode(app, tenant["id"])

    resp = admin_client.post(
        "/governance/mode/change",
        data={"mode": prior},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _mode(app, tenant["id"]) == prior


def test_governance_mode_change_invalid_refused(app, admin_client, tenant):
    """POST with invalid mode string -> SodError caught, redirect, no change."""
    prior = _mode(app, tenant["id"])

    resp = admin_client.post(
        "/governance/mode/change",
        data={"mode": "GARBAGE"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _mode(app, tenant["id"]) == prior
