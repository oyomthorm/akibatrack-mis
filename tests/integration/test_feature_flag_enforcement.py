"""
Integration tests for the @require_feature decorator.

The `test_feature_flags.py` file exercises the service layer and the
UI. This file exercises the decorator through real HTTP requests.

The test routes are registered by `create_app()` when `TESTING=True`
via `register_test_routes()` in
`app/tenants/features/routes.py`. They are registered on the app
directly (not as a blueprint) so no fixture has to fight Flask's
"no blueprint registration after first request" guard.

Coverage:
  - Feature on -> route returns 200.
  - Feature off -> route returns 404 (not 403).
  - Feature unknown -> 404.
  - Unauthenticated request -> 302 to login.
  - Cross-tenant isolation: flag state is per-tenant.
  - Per-request cache behavior.
"""

import uuid
from contextlib import contextmanager

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.features.models import TenantFeatureFlag
from app.tenants.identity.models import Role, User

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_orm(tenant_dict):
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


@contextmanager
def _tenant_ctx(tenant_dict):
    set_tenant(_tenant_orm(tenant_dict))
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_dict['id'])}"))
        yield
    finally:
        clear_tenant()


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    with app.app_context(), _tenant_ctx(tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
            db.session.commit()
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.set_password(password)
            db.session.commit()
        return u.id, u.username


def _login(client, slug, username, password="test-password-1"):
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )


def _set_flag(app, tenant, flag, enabled):
    with app.app_context(), _tenant_ctx(tenant):
        row = TenantFeatureFlag.query.filter_by(flag=flag).first()
        if row is None:
            row = TenantFeatureFlag(flag=flag, enabled=enabled)
            db.session.add(row)
        else:
            row.enabled = enabled
        db.session.commit()


def _clear_flag(app, tenant, flag):
    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.filter_by(flag=flag).delete()
        db.session.commit()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_decorator_allows_when_flag_on(app, client, tenant):
    _set_flag(app, tenant, "api_access", True)
    _make_user(app, tenant, username="feat-on", role_name="tenant_admin")
    _login(client, tenant["slug"], "feat-on")

    resp = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True}


def test_decorator_aborts_404_when_flag_off(app, client, tenant):
    _clear_flag(app, tenant, "api_access")
    _make_user(app, tenant, username="feat-off", role_name="tenant_admin")
    _login(client, tenant["slug"], "feat-off")

    resp = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 404


def test_decorator_aborts_404_for_unknown_flag(app, client, tenant):
    _make_user(app, tenant, username="feat-unknown", role_name="tenant_admin")
    _login(client, tenant["slug"], "feat-unknown")

    resp = client.get(
        "/__test/unknown-flag",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 404


def test_decorator_runs_after_login_required(app, client, tenant):
    """Unauthenticated request hits @login_required first (302),
    not @require_feature (404)."""
    _clear_flag(app, tenant, "api_access")

    resp = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code in (302, 303)
    assert "/auth/login" in resp.headers.get("Location", "")


def test_decorator_is_per_tenant(app, client, tenant):
    """Tenant A's flag state does not affect tenant B."""
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    # Tenant A: flag on.
    _set_flag(app, tenant, "api_access", True)

    # Tenant B: unique slug.
    suffix = uuid.uuid4().hex[:6]
    b_slug = f"feat-rls-{suffix}"

    with app.app_context(), _tenant_ctx(tenant):
        b, _ = ProvisioningService.create(
            slug=b_slug,
            name=f"Feature RLS {suffix}",
            edition="sacco",
            admin_email=f"admin@{b_slug}.ug",
            admin_password="strong-password-1",
        )
        b_id = b.id

    tenant_b_dict = {"id": b_id, "slug": b_slug, "name": b_slug}
    _clear_flag(app, tenant_b_dict, "api_access")

    # Tenant A request → 200.
    _make_user(app, tenant, username="a-admin", role_name="tenant_admin")
    _login(client, tenant["slug"], "a-admin")
    resp_a = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp_a.status_code == 200, f"tenant A should see the flag on; got {resp_a.status_code}"

    # Tenant B request → 404.
    client_b = app.test_client()
    _make_user(app, tenant_b_dict, username="b-admin", role_name="tenant_admin")
    _login(client_b, b_slug, "b-admin")
    resp_b = client_b.get(
        "/__test/feature-gated",
        headers={"Host": f"{b_slug}.localhost"},
    )
    assert resp_b.status_code == 404, (
        f"tenant B should see the flag off; got {resp_b.status_code}. "
        f"B's request: {resp_b.data[:200]!r}"
    )


def test_feature_service_cache_is_per_request(app, client, tenant):
    """Feature flags are resolved fresh on every request."""
    _clear_flag(app, tenant, "api_access")

    _make_user(app, tenant, username="cache-admin", role_name="tenant_admin")
    _login(client, tenant["slug"], "cache-admin")

    r1 = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert r1.status_code == 404, f"no row → default False → expected 404; got {r1.status_code}"

    _set_flag(app, tenant, "api_access", True)

    r2 = client.get(
        "/__test/feature-gated",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert r2.status_code == 200, f"row enabled → expected 200; got {r2.status_code}"
