"""ADR-0053 D14 -- cross-edition verification (Phase 10.6).

Verifies that edition-scoped behavior actually works end-to-end for a
tenant in a non-default edition. Complements existing coverage:

  test_feature_gating.py       -- route-level feature gates (10.4b)
  test_member_label.py         -- member_label() helper strings (10.5b-1)
  test_tenant_provisioning.py  -- provisioning seeds per edition
  test_moneylender_returns.py  -- ml.* generators (10.5a)

What this file adds (nothing existing proves it):

  A. Vocabulary renders   -- the helper returns the right string;
                              no test until now proves a TEMPLATE
                              renders it. This is the retrofit's
                              end-to-end proof.
  B. list_definitions filter -- 10.5a's edition filter on the returns
                                dashboard, tested at the service level.
  F. Provisioning seed    -- test_member_label.py passes via fallback
                              even if the seed didn't land. This test
                              asserts the seed explicitly.

Design notes:

  - Provisioning + login helpers copied verbatim from
    test_feature_gating.py. Same SET LOCAL f-string pattern (Postgres
    rejects bind params in SET).
  - No session-scoped fixtures -- each test provisions its own tenant,
    matching the precedent. Adds ~5 sec/test but eliminates state
    pollution. File runs ~60-90 sec.
  - Section A samples two retrofit pages that render unconditionally
    for tenant_admin. /dashboard/ was originally included but 404s
    for freshly-provisioned tenants (route-level gate not on
    savings/shares -- investigate separately as debt [89]). Not a
    vocabulary defect; the retrofit itself is not implicated.
  - Section B is service-level, not HTTP, because compute_deadlines
    may use its own query path rather than list_definitions();
    testing the function directly closes 10.5a's contract. Signature
    is list_definitions(tenant_id).
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant as _Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)
from app.tenants.identity.models import Role, User

# ---------------------------------------------------------------------------
# Helpers -- copied from test_feature_gating.py
# ---------------------------------------------------------------------------


@contextmanager
def _tenant_ctx(tenant_id):
    """Contextvar + RLS SET LOCAL. Both required for tenant-scoped reads."""
    t = db.session.get(_Tenant, int(tenant_id))
    set_tenant(t)
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
        yield t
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
        db.session.commit()
        return u.id


def _provision(app, edition):
    tag = uuid.uuid4().hex[:8]
    slug = f"cx-{edition[:3]}-{tag}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"Cross-Edition {edition} {tag}",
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
# Section A -- vocabulary renders (end-to-end retrofit proof)
# ---------------------------------------------------------------------------


# (path, sacco_needle, moneylender_needle, description)
# Both pages render the target element unconditionally for tenant_admin:
#   /members/                  -- 70c0d6b (C1), <h1> before any {% if %}
#   /notifications/preferences -- C6, filter label before {% if %}
_PAGES = [
    (
        "/members/",
        b'<h1 class="h3 mb-0">Members</h1>',
        b'<h1 class="h3 mb-0">Customers</h1>',
        "members list h1",
    ),
    (
        "/notifications/preferences",
        b'<label class="form-label small mb-1">Member</label>',
        b'<label class="form-label small mb-1">Customer</label>',
        "preferences filter label",
    ),
]


@pytest.mark.parametrize("path,sacco_needle,ml_needle,desc", _PAGES)
def test_sacco_renders_member_vocabulary(
    app,
    client,
    path,
    sacco_needle,
    ml_needle,
    desc,
):
    """SACCO tenant renders 'Member'/'Members' on retrofit pages."""
    tenant = _provision(app, "sacco")
    _make_user(
        app,
        tenant["id"],
        username="cx-sacco",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "cx-sacco")

    resp = client.get(
        path,
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200, f"{desc}: sacco should 200: {_describe(resp)}"
    assert sacco_needle in resp.data, (
        f"{desc}: sacco page missing {sacco_needle!r}: "
        f"len={len(resp.data)} body_tail={resp.data[-500:]!r}"
    )
    assert ml_needle not in resp.data, f"{desc}: sacco page wrongly contains {ml_needle!r}"


@pytest.mark.parametrize("path,sacco_needle,ml_needle,desc", _PAGES)
def test_moneylender_renders_customer_vocabulary(
    app,
    client,
    path,
    sacco_needle,
    ml_needle,
    desc,
):
    """Moneylender tenant renders 'Customer'/'Customers' on same pages."""
    tenant = _provision(app, "moneylender")
    _make_user(
        app,
        tenant["id"],
        username="cx-ml",
        role_name="tenant_admin",
    )
    _login(client, tenant["slug"], "cx-ml")

    resp = client.get(
        path,
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200, f"{desc}: moneylender should 200: {_describe(resp)}"
    assert ml_needle in resp.data, (
        f"{desc}: moneylender page missing {ml_needle!r}: "
        f"len={len(resp.data)} body_tail={resp.data[-500:]!r}"
    )
    assert (
        sacco_needle not in resp.data
    ), f"{desc}: moneylender page wrongly contains {sacco_needle!r}"


# ---------------------------------------------------------------------------
# Section B -- list_definitions edition filter (10.5a end-to-end)
# ---------------------------------------------------------------------------


def _seed_definition(app, tenant_id, *, code, applies_to, cadence="monthly"):
    """Create a ReturnDefinition scoped to tenant_id=None (global), visible
    to whichever edition matches applies_to."""
    from app.tenants.regulatory.models import ReturnDefinition

    with app.app_context(), _tenant_ctx(tenant_id):
        d = ReturnDefinition(
            tenant_id=None,
            code=code,
            name=f"Cross-edition test {code}",
            cadence=cadence,
            applies_to=applies_to,
            active=True,
            version=1,
            effective_from=date(2020, 3, 20),
            filing_window_days=15,
        )
        db.session.add(d)
        db.session.commit()
        return d.id


def test_sacco_list_definitions_excludes_moneylender_only(app):
    """SACCO tenant's list_definitions(tenant_id) must not return
    applies_to='moneylender'."""
    from app.tenants.regulatory.services.dashboard_service import (
        list_definitions,
    )

    tenant = _provision(app, "sacco")
    _seed_definition(
        app,
        tenant["id"],
        code="cx_sacco_only",
        applies_to="sacco",
    )
    _seed_definition(
        app,
        tenant["id"],
        code="cx_ml_only_1",
        applies_to="moneylender",
    )

    with app.app_context(), _tenant_ctx(tenant["id"]):
        defs = list_definitions(tenant["id"])
        codes = {d.code for d in defs}

    assert "cx_sacco_only" in codes, f"sacco tenant must see sacco-scoped defs: got {sorted(codes)}"
    assert "cx_ml_only_1" not in codes, (
        f"sacco tenant leaked moneylender-scoped defs: " f"got {sorted(codes)}"
    )


def test_moneylender_list_definitions_excludes_sacco_only(app):
    """Moneylender tenant's list_definitions(tenant_id) must not return
    applies_to='sacco'."""
    from app.tenants.regulatory.services.dashboard_service import (
        list_definitions,
    )

    tenant = _provision(app, "moneylender")
    _seed_definition(
        app,
        tenant["id"],
        code="cx_ml_only_2",
        applies_to="moneylender",
    )
    _seed_definition(
        app,
        tenant["id"],
        code="cx_sacco_only_2",
        applies_to="sacco",
    )

    with app.app_context(), _tenant_ctx(tenant["id"]):
        defs = list_definitions(tenant["id"])
        codes = {d.code for d in defs}

    assert (
        "cx_ml_only_2" in codes
    ), f"moneylender tenant must see ml-scoped defs: got {sorted(codes)}"
    assert "cx_sacco_only_2" not in codes, (
        f"moneylender tenant leaked sacco-scoped defs: " f"got {sorted(codes)}"
    )


# ---------------------------------------------------------------------------
# Section F -- provisioning seed lands in TenantConfig.settings
# ---------------------------------------------------------------------------


def test_provisioning_seeds_member_label_in_settings(app):
    """ProvisioningService.create() must write member_label into
    TenantConfig.settings, not just rely on the runtime edition fallback.

    test_member_label.py::test_moneylender_default passes even if the
    seed failed, because member_label() falls back to _DEFAULTS based
    on current_edition(). This test closes that gap: it inspects
    settings directly. If it fails, the provisioning seed path is
    broken and every future tenant will rely on the fallback instead
    of an explicit stored value.
    """
    from app.platform.tenants.models import TenantConfig

    ml_tenant = _provision(app, "moneylender")
    sacco_tenant = _provision(app, "sacco")

    with app.app_context(), _tenant_ctx(ml_tenant["id"]):
        cfg = (
            db.session.query(TenantConfig)
            .filter_by(
                tenant_id=ml_tenant["id"],
            )
            .one()
        )
        s = cfg.settings or {}
        assert s.get("member_label") == "Customer", (
            f"moneylender provisioning did not seed member_label: "
            f"settings keys={sorted(s.keys())} "
            f"member_label={s.get('member_label')!r}"
        )
        assert s.get("member_label_plural") == "Customers", (
            f"moneylender provisioning did not seed member_label_plural: "
            f"value={s.get('member_label_plural')!r}"
        )

    with app.app_context(), _tenant_ctx(sacco_tenant["id"]):
        cfg = (
            db.session.query(TenantConfig)
            .filter_by(
                tenant_id=sacco_tenant["id"],
            )
            .one()
        )
        s = cfg.settings or {}
        assert s.get("member_label") == "Member", (
            f"sacco provisioning did not seed member_label: "
            f"settings keys={sorted(s.keys())} "
            f"member_label={s.get('member_label')!r}"
        )
        assert s.get("member_label_plural") == "Members", (
            f"sacco provisioning did not seed member_label_plural: "
            f"value={s.get('member_label_plural')!r}"
        )
