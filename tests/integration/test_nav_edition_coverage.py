"""Sidebar nav adapts per edition (ADR-0053 D4, D10, D16).

10.6's cross-edition verification proved the ROUTES return 404 for
editions that lack a feature, but nothing proved the NAV LINKS are
hidden. A moneylender tenant_admin saw Savings / Shares / Dividends /
Governance in the sidebar; every one of those click targets 404'd.

This file closes that class of bug at the template level. It renders
/members/ (a page known to work across all four editions from 10.6's
test_cross_edition_verification.py) under each edition and asserts
edition-appropriate link text is present or absent.

Assertions use the visible <span> label text (e.g. b">Savings<"), not
the exact href, because url_for route targets can change without
changing the nav semantics.

Motivation: the nav-edition fix (see commit body) is template-only and
had no test coverage. This test prevents regressions.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager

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
    t = db.session.get(_Tenant, int(tenant_id))
    set_tenant(t)
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
        yield
    finally:
        clear_tenant()


def _make_tenant_admin(app, tenant_id):
    with app.app_context(), _tenant_ctx(tenant_id):
        role = Role.query.filter_by(
            name="tenant_admin",
            tenant_id=None,
        ).first()
        assert role is not None, "tenant_admin role not seeded"
        u = User.query.filter_by(
            tenant_id=tenant_id,
            username="nav-admin",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant_id,
                username="nav-admin",
                email="nav-admin@nav.test",
                role_id=role.id,
                active=True,
            )
            u.set_password("test-password-1")
            db.session.add(u)
        db.session.commit()
        return u.id


def _provision(app, edition):
    tag = uuid.uuid4().hex[:8]
    slug = f"nav-{edition[:3]}-{tag}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"Nav {edition} {tag}",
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
    assert resp.status_code in (302, 303), f"login failed: {resp.status_code} {resp.data[:200]!r}"


# Per-edition nav assertions against the visible <span> label text
# rendered by base.html. Distinct from hrefs so route-target changes
# don't break the test for the wrong reason.
_NAV = {
    "moneylender": {
        # The primary fix: none of these should appear for moneylender.
        "must_not_contain": [
            b">Savings<",
            b">Savings products<",
            b">Shares<",
            b">Dividends<",
            b">Governance<",
        ],
    },
    "sacco": {
        # Regression guard: sacco had all of these before the fix and
        # should still have all of them.
        "must_contain": [
            b">Savings<",
            b">Shares<",
            b">Governance<",
        ],
    },
    "group": {
        # Group edition defaults: shares=True, savings=False. But the
        # group nav branch doesn't render a "Shares" link today (group
        # uses "Share-out" — a cycle concept, not share accounts). The
        # assertion here is limited to what the fix changes: savings
        # must be absent (feature_enabled('savings') = False for group
        # per FLAG_DEFAULTS_BY_EDITION).
        "must_not_contain": [b">Savings<"],
    },
    "hybrid": {
        # Regression guard: hybrid's feature profile matches sacco.
        "must_contain": [b">Savings<", b">Shares<"],
    },
}


@pytest.mark.parametrize("edition", list(_NAV.keys()))
def test_sidebar_nav_matches_edition(app, client, edition):
    """Sidebar renders only edition-appropriate links.

    Uses /members/ — a page known to work for all four editions per
    10.6 (test_cross_edition_verification.py). That page extends
    layouts/base.html, so the sidebar is present in the rendered HTML.
    """
    tenant = _provision(app, edition)
    _make_tenant_admin(app, tenant["id"])
    _login(client, tenant["slug"], "nav-admin")

    resp = client.get(
        "/members/",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200, (
        f"{edition}: /members/ should 200; got {resp.status_code}. " f"body={resp.data[:200]!r}"
    )

    specs = _NAV[edition]
    for needle in specs.get("must_contain", []):
        assert needle in resp.data, (
            f"{edition}: nav should contain {needle!r} but doesn't. "
            f"Either the sidebar rendered the wrong edition branch or "
            f"a required section is missing."
        )
    for needle in specs.get("must_not_contain", []):
        assert needle not in resp.data, (
            f"{edition}: nav should NOT contain {needle!r} but does. "
            f"This is exactly the bug the nav-edition fix closes; "
            f"either the fix regressed or the sidebar logic is "
            f"consulting the wrong signal (permission vs feature flag "
            f"vs edition)."
        )
