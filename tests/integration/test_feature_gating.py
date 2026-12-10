"""ADR-0053 D4 -- edition-gated savings/shares routes.

Phase 10.4b integration tests. Exercises the FLAG_DEFAULTS_BY_EDITION
fallback end-to-end through HTTP: moneylender tenants cannot reach
savings or shares routes; SACCO and hybrid tenants can; group tenants
get shares but not savings.

Provisioning is done directly (each test specifies its own edition).
User creation wraps in tenant_context (contextvar + SET LOCAL) so RLS
permits the INSERT; without it the INSERT is silently blocked and
login fails 302. Mirrors the working pattern in
test_feature_flag_enforcement.py.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant as _Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)
from app.tenants.identity.models import Role, User


@contextmanager
def _tenant_ctx(tenant_id):
    """Contextvar + RLS SET LOCAL. Both required for tenant INSERTs."""
    t = db.session.get(_Tenant, int(tenant_id))
    set_tenant(t)
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
        yield
    finally:
        clear_tenant()


def _make_user(
    app,
    tenant_id,
    *,
    username,
    role_name,
    password="test-password-1",
):
    with app.app_context(), _tenant_ctx(tenant_id):
        role = Role.query.filter_by(
            name=role_name,
            tenant_id=None,
        ).first()
        assert role is not None, f"role {role_name!r} not seeded"
        u = User.query.filter_by(
            tenant_id=tenant_id,
            username=username,
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant_id,
                username=username,
                email=f"{username}@{username}.test",
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.set_password(password)
        db.session.commit()
        return u.id


def _provision(app, edition):
    tag = uuid.uuid4().hex[:8]
    slug = f"fg-{edition[:3]}-{tag}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"Feature Gating {edition} {tag}",
            edition=edition,
            admin_email=f"admin@{slug}.test",
            admin_password="strong-password-1",
        )
        return {"id": t.id, "slug": t.slug, "edition": edition}


def _login(client, slug, username, password="test-password-1"):
    resp = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )
    # 200 = login page re-rendered (auth failed). 302/303 = success.
    assert resp.status_code in (302, 303), (
        f"login failed for {username!r}: " f"status={resp.status_code} body={resp.data[:200]!r}"
    )
    return resp


def _describe(resp):
    return (
        f"status={resp.status_code} "
        f"location={resp.headers.get('Location', '-')} "
        f"body={resp.data[:200]!r}"
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/savings/", "/shares/"])
def test_moneylender_blocked_from_savings_and_shares(app, client, path):
    tenant = _provision(app, "moneylender")
    _make_user(
        app,
        tenant["id"],
        username="ml-admin",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "ml-admin")

    resp = client.get(
        path,
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    # 404 from @require_feature -- the flag is off for moneylender.
    assert resp.status_code == 404, f"moneylender should get 404 on {path}: {_describe(resp)}"


@pytest.mark.parametrize("path", ["/savings/", "/shares/"])
def test_sacco_allows_savings_and_shares(app, client, path):
    tenant = _provision(app, "sacco")
    _make_user(
        app,
        tenant["id"],
        username="sacco-admin",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "sacco-admin")

    resp = client.get(
        path,
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200, f"sacco should get 200 on {path} (followed): {_describe(resp)}"


def test_group_allows_shares_but_blocks_savings(app, client):
    tenant = _provision(app, "group")
    _make_user(
        app,
        tenant["id"],
        username="grp-admin",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "grp-admin")

    r_shares = client.get(
        "/shares/",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert r_shares.status_code == 200, f"group should get 200 on /shares/: {_describe(r_shares)}"

    r_savings = client.get(
        "/savings/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert (
        r_savings.status_code == 404
    ), f"group should get 404 on /savings/: {_describe(r_savings)}"


def test_hybrid_allows_both(app, client):
    tenant = _provision(app, "hybrid")
    _make_user(
        app,
        tenant["id"],
        username="hyb-admin",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "hyb-admin")

    for path in ("/savings/", "/shares/"):
        resp = client.get(
            path,
            headers={"Host": f"{tenant['slug']}.localhost"},
            follow_redirects=True,
        )
        assert resp.status_code == 200, f"hybrid should get 200 on {path}: {_describe(resp)}"


# ---------------------------------------------------------------------------
# [95] SOD edition gating
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "edition,expected",
    [
        ("sacco", True),
        ("moneylender", True),
        ("hybrid", True),
        ("group", False),
    ],
)
def test_sod_flag_defaults_by_edition(app, edition, expected):
    """[95] 'sod' flag defaults: True for sacco/moneylender/hybrid, False for group."""
    from app.tenants.features.services.feature_service import FeatureService

    tenant = _provision(app, edition)
    with app.app_context(), _tenant_ctx(tenant["id"]):
        assert (
            FeatureService.is_enabled("sod") is expected
        ), f"edition={edition} expected sod={expected}"


def test_is_sod_enforced_mirrors_flag(app):
    """[95] is_sod_enforced() delegates to the 'sod' feature flag."""
    from app.core.security.sod import is_sod_enforced
    from app.tenants.features.services.feature_service import FeatureService

    tenant = _provision(app, "group")
    with app.app_context(), _tenant_ctx(tenant["id"]):
        assert is_sod_enforced() is False
        assert is_sod_enforced() == FeatureService.is_enabled("sod")


def test_is_required_returns_false_for_group_edition(app):
    """[95] Group edition bypasses savings approval threshold (defense-in-depth)."""
    from app.tenants.savings.services.maker_checker_service import is_required

    tenant = _provision(app, "group")
    with app.app_context(), _tenant_ctx(tenant["id"]):
        assert is_required(tenant["id"], Decimal("10_000_000")) is False


def test_is_required_returns_true_for_sacco_edition(app):
    """[95] Sacco edition still enforces threshold (positive control)."""
    from app.tenants.savings.services.maker_checker_service import is_required

    tenant = _provision(app, "sacco")
    with app.app_context(), _tenant_ctx(tenant["id"]):
        assert is_required(tenant["id"], Decimal("10_000_000")) is True
