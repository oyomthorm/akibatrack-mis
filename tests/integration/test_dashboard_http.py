"""HTTP coverage: dashboard rendering + KPI gating (Phase 5.5 / 13a).

Phase 5.5 (this file's origin): asserts / renders for managers with
all quick links. Catches url_for typos and template drift that unit
tests cannot see.

Phase 13a F1/F2 (s67): SACCO-wide KPI totals are now gated on
"report.view". Prior to the fix, any @login_required user (teller,
loan_officer, member) saw total_savings / loans_outstanding /
cash_on_hand / member_count. The gate lives at the route (skip the
aggregate queries entirely), and index.html's {% if kpis %} block
is the defensive second layer. Both dimensions are tested here.

Regression context (Phase 5.5): the first version of index.html
used `loans.list_applications`; the actual endpoint is
`loans.applications_list`. Debug-mode render failed with BuildError;
this file would have caught it.
"""

from __future__ import annotations

import pytest


def _role_client(app, tenant, role_name, username):
    """Create (or refresh) a tenant user with `role_name` and log in.

    Returns (test_client, host_header). The role is created here if
    the tenant does not yet have it seeded (mirrors the pattern in
    test_role_smoke._ensure_user). Uses ENFORCE_2FA_FOR_PRIVILEGED
    fall-through so privileged roles can log in via /auth/login.
    """
    from app.core.tenancy.context import set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    password = "dash-test-pw-1"
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        if role is None:
            role = Role(name=role_name, tenant_id=None)
            db.session.add(role)
            db.session.flush()
        existing = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if existing is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@example.ug",
                full_name=username,
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
            db.session.commit()
        else:
            existing.set_password(password)
            existing.role_id = role.id
            existing.active = True
            db.session.commit()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert resp.status_code in (302, 303), (
        f"login failed for {username} ({role_name}): "
        f"{resp.status_code} {resp.headers.get('Location')!r}"
    )
    return client, host


# ---------------------------------------------------------------------------


# Renders-for-manager (Phase 5.5, unchanged by 13a)


# ---------------------------------------------------------------------------


def test_dashboard_renders_for_manager(http_client):
    """Manager has all read perms -> all six quick-links + KPI cards render."""
    resp = http_client.get("/")
    assert (
        resp.status_code == 200
    ), f"dashboard failed - {resp.status_code}, body: {resp.data[:500]!r}"

    # KPI section (manager holds report.view)
    assert b"Loans outstanding" in resp.data
    assert b"Loans outstanding" in resp.data
    assert b"Cash on hand" in resp.data
    assert b"Active members" in resp.data

    # Quick links
    assert b"Quick links" in resp.data
    assert b"Members" in resp.data
    assert b"Savings" in resp.data
    assert b"Loans" in resp.data
    assert b"Bank reconciliation" in resp.data
    assert b"Trial balance" in resp.data
    assert b"Reports" in resp.data


# ---------------------------------------------------------------------------


# Phase 13a F1/F2: KPI gating


# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role,uname",
    [
        ("tenant_admin", "dash_kpi_admin"),
        ("manager", "dash_kpi_mgr"),
        ("accountant", "dash_kpi_acct"),
        ("auditor", "dash_kpi_audit"),
    ],
)
def test_kpi_visible_for_report_view_roles(app, tenant, role, uname):
    """roles that hold report.view see the 4 KPI totals."""
    client, host = _role_client(app, tenant, role, uname)
    resp = client.get("/", headers={"Host": host})
    assert resp.status_code == 200, resp.data[:500]
    assert b"Loans outstanding" in resp.data
    assert b"Loans outstanding" in resp.data
    assert b"Cash on hand" in resp.data


@pytest.mark.parametrize(
    "role,uname",
    [
        ("teller", "dash_kpi_teller"),
        ("loan_officer", "dash_kpi_lo"),
    ],
)
def test_kpi_hidden_for_no_report_view_roles(app, tenant, role, uname):
    """Teller/loan_officer land on / post-login but must not see totals."""
    client, host = _role_client(app, tenant, role, uname)
    resp = client.get("/", headers={"Host": host})
    assert resp.status_code == 200, resp.data[:500]
    assert b"Loans outstanding" not in resp.data
    assert b"Loans outstanding" not in resp.data
    assert b"Cash on hand" not in resp.data

    # Negative control: page still rendered (title + welcome)
    assert b"Dashboard" in resp.data


def test_route_does_not_invoke_summary_for_teller(app, tenant, monkeypatch):
    """Route-level guard: for teller, SaccoDashboardService.summary()
    must not run at all (not just hide the result in the template).
    Proves the gate suppresses the four aggregate queries, not just
    the visible output."""
    from app.tenants.dashboard.services import sacco_dashboard_service as sds_module

    calls = []

    def _spy(cls):
        calls.append("hit")
        return {"kpis": None}

    monkeypatch.setattr(
        sds_module.SaccoDashboardService,
        "summary",
        classmethod(_spy),
    )
    client, host = _role_client(app, tenant, "teller", "dash_skip_teller")
    client.get("/", headers={"Host": host})
    assert calls == [], (
        f"SaccoDashboardService.summary should not run for teller, "
        f"but was called {len(calls)} time(s)"
    )


# ---------------------------------------------------------------------------


# Low-permission role (Phase 5.5 origin, assertion flipped by 13a)


# ---------------------------------------------------------------------------


def test_dashboard_low_perm_renders(app, tenant):
    """Member role: no KPI cards (Phase 13a F2 fix), no permission-gated
    quick links. The Quick links header still renders.

    Pre-s67 behaviour (this test's original form): member saw all
    four KPI totals because the route only enforced @login_required.
    Post-s67 the KPI row is gated on report.view, which member does
    not hold; the flip of the assertion below is the security proof.
    """
    client, host = _role_client(app, tenant, "member", "dash_member")
    resp = client.get("/", headers={"Host": host})
    assert resp.status_code == 200

    # KPI row gated on report.view since Phase 13a F1/F2.
    assert b"Loans outstanding" not in resp.data
    assert b"Loans outstanding" not in resp.data

    # Quick links header always renders; member holds only self.read.
    assert b"Quick links" in resp.data
    assert b"Trial balance" not in resp.data


# ---------------------------------------------------------------------------


# Theme toggle presence (Phase 5.5, unchanged)


# ---------------------------------------------------------------------------


def test_dashboard_has_theme_toggle(http_client):
    """Presence check: toggle button + app.js on the page."""
    resp = http_client.get("/")
    assert resp.status_code == 200
    assert b'id="theme-toggle"' in resp.data
    assert b"/static/core/js/app.js" in resp.data


@pytest.mark.parametrize(
    "role,uname,expected_copy",
    [
        ("teller", "dash_fallback_teller", b"Teller workspace"),
        ("loan_officer", "dash_fallback_lo", b"Loan officer workspace"),
    ],
)
def test_no_report_view_roles_see_role_specific_fallback(app, tenant, role, uname, expected_copy):
    """Regression test for [108] closed s109.

    Post-s67 the ``{% if kpis %}`` block renders nothing for no-report.view
    roles, leaving a visually blank dashboard. This asserts a role-specific
    fallback alert renders instead, coexists with the Quick links header,
    and does not leak KPI totals.
    """
    client, host = _role_client(app, tenant, role, uname)
    resp = client.get("/", headers={"Host": host})
    assert resp.status_code == 200
    assert expected_copy in resp.data, (
        "expected fallback copy " + repr(expected_copy) + " for role " + repr(role)
    )
    assert b"Quick links" in resp.data
    assert b"Loans outstanding" not in resp.data
