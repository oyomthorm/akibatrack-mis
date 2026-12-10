"""HTTP tests for /governance/ (Phase 10.3a Session 2, ADR-0057 D14).

Patterns mirror test_loan_products.py: explicit _make_user + _login_as
helpers, Host-header scoping, CSRF disabled in test client fixture.
Catalogue seeding is idempotent (checks existence) so it works across
multiple tests without teardown.
"""

import datetime as dt

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.governance.models import (
    BodyCatalogue,
    GovernanceMember,
    PositionCatalogue,
)
from app.tenants.identity.models import Role, User


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    """Create (or reset) a user in `tenant` with a role. Returns the id."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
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
            else:
                u.active = True
                u.deleted_at = None
                u.failed_logins = 0
                u.locked_until = None
                u.role_id = role.id
                u.set_password(password)
            db.session.commit()
            return u.id
        finally:
            clear_tenant()


def _login_as(client, slug, username, password="test-password-1"):
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )


def _seed_catalogues(app, tenant):
    """Idempotent: skips if rows already exist."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            if BodyCatalogue.query.filter_by(tenant_id=tenant["id"]).first() is None:
                for code, disp in (
                    ("BOARD", "Board"),
                    ("SUPERVISORY", "Supervisory"),
                    ("VETTING", "Vetting"),
                ):
                    db.session.add(
                        BodyCatalogue(
                            tenant_id=tenant["id"],
                            code=code,
                            display_name=disp,
                            min_size=3,
                            max_size=9,
                            quorum_size=2,
                            term_years=3,
                            requires_tenant_config=False,
                            jurisdiction="UG",
                        )
                    )
            if PositionCatalogue.query.filter_by(tenant_id=tenant["id"]).first() is None:
                for code, disp, officer in (
                    ("CHAIR", "Chairperson", True),
                    ("TREASURER", "Treasurer", True),
                    ("MEMBER", "Ordinary Member", False),
                ):
                    db.session.add(
                        PositionCatalogue(
                            tenant_id=tenant["id"],
                            code=code,
                            display_name=disp,
                            requires_board_membership=officer,
                            is_officer=officer,
                            is_standard=True,
                        )
                    )
            db.session.commit()
        finally:
            clear_tenant()


def _host(tenant):
    return f"{tenant['slug']}.localhost"


@pytest.fixture
def client(app):
    app.config["WTF_CSRF_ENABLED"] = False
    return app.test_client()


# ---------------------------------------------------------------------------
# Read route permission gating
# ---------------------------------------------------------------------------


def test_list_200_for_tenant_admin(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_admin", role_name="tenant_admin")
    _login_as(client, tenant["slug"], "gov_admin")
    r = client.get("/governance/", headers={"Host": _host(tenant)})
    assert r.status_code == 200


def test_list_403_for_teller(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_teller", role_name="teller")
    _login_as(client, tenant["slug"], "gov_teller")
    r = client.get("/governance/", headers={"Host": _host(tenant)})
    assert r.status_code == 403


def test_list_403_for_loan_officer(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_lo", role_name="loan_officer")
    _login_as(client, tenant["slug"], "gov_lo")
    r = client.get("/governance/", headers={"Host": _host(tenant)})
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# Read route happy paths
# ---------------------------------------------------------------------------


def test_expiry_200_for_manager(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_mgr", role_name="manager")
    _login_as(client, tenant["slug"], "gov_mgr")
    r = client.get("/governance/expiry", headers={"Host": _host(tenant)})
    assert r.status_code == 200
    assert b"Term Expiry Report" in r.data


def test_conflicts_placeholder_renders(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_acct", role_name="accountant")
    _login_as(client, tenant["slug"], "gov_acct")
    r = client.get("/governance/conflicts", headers={"Host": _host(tenant)})
    assert r.status_code == 200


def test_history_default_200(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_h", role_name="manager")
    _login_as(client, tenant["slug"], "gov_h")
    r = client.get("/governance/history", headers={"Host": _host(tenant)})
    assert r.status_code == 200


def test_history_with_as_of_200(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_h2", role_name="manager")
    _login_as(client, tenant["slug"], "gov_h2")
    r = client.get(
        "/governance/history?as_of=2026-06-15",
        headers={"Host": _host(tenant)},
    )
    assert r.status_code == 200


def test_history_invalid_as_of_flashes_and_redirects(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_h3", role_name="manager")
    _login_as(client, tenant["slug"], "gov_h3")
    r = client.get(
        "/governance/history?as_of=not-a-date",
        headers={"Host": _host(tenant)},
        follow_redirects=False,
    )
    assert r.status_code == 302
    assert "/governance/history" in r.headers.get("Location", "")


# ---------------------------------------------------------------------------
# Write route gating + happy paths
# ---------------------------------------------------------------------------


def test_appoint_get_200_for_tenant_admin(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_a", role_name="tenant_admin")
    _login_as(client, tenant["slug"], "gov_a")
    r = client.get("/governance/new", headers={"Host": _host(tenant)})
    assert r.status_code == 200


def test_appoint_get_403_for_manager(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_a2", role_name="manager")
    _login_as(client, tenant["slug"], "gov_a2")
    r = client.get("/governance/new", headers={"Host": _host(tenant)})
    assert r.status_code == 403


def test_appoint_post_creates_row(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_a3", role_name="tenant_admin")
    target_id = _make_user(app, tenant, username="target_user", role_name="teller")
    _login_as(client, tenant["slug"], "gov_a3")
    r = client.post(
        "/governance/new",
        data={
            "body_code": "BOARD",
            "position_code": "MEMBER",
            "person_user_id": str(target_id),
            "term_start": "2026-01-01",
            "term_end": "",
        },
        headers={"Host": _host(tenant)},
        follow_redirects=False,
    )
    assert r.status_code == 302
    assert "/governance/" in r.headers.get("Location", "")

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = GovernanceMember.query.filter_by(
                tenant_id=tenant["id"],
                person_user_id=target_id,
            ).first()
            assert row is not None
            assert row.status == "ACTIVE"
            assert row.body_code == "BOARD"
            assert row.entity_type == "SACCO"
            assert row.entity_id == tenant["id"]
        finally:
            clear_tenant()


def test_appoint_post_unknown_body_rejected_by_wtforms(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_a4", role_name="tenant_admin")
    target_id = _make_user(app, tenant, username="target2", role_name="teller")
    _login_as(client, tenant["slug"], "gov_a4")
    r = client.post(
        "/governance/new",
        data={
            "body_code": "NONEXISTENT",
            "position_code": "MEMBER",
            "person_user_id": str(target_id),
            "term_start": "2026-01-01",
            "term_end": "",
        },
        headers={"Host": _host(tenant)},
        follow_redirects=False,
    )
    # WTForms rejects invalid choice -> 200 re-render, no row
    assert r.status_code == 200
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            assert (
                GovernanceMember.query.filter_by(
                    tenant_id=tenant["id"],
                    person_user_id=target_id,
                ).first()
                is None
            )
        finally:
            clear_tenant()


def test_remove_post_updates_status(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_r", role_name="tenant_admin")
    target_id = _make_user(app, tenant, username="target3", role_name="teller")

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code="BOARD",
                position_code="MEMBER",
                person_user_id=target_id,
                term_start=dt.date(2026, 1, 1),
                appointment_source="ELECTED",
            )
            db.session.add(row)
            db.session.commit()
            row_id = row.id
        finally:
            clear_tenant()

    _login_as(client, tenant["slug"], "gov_r")
    r = client.post(
        f"/governance/{row_id}/remove",
        data={"removed_reason": "resignation"},
        headers={"Host": _host(tenant)},
        follow_redirects=False,
    )
    assert r.status_code == 302

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = db.session.get(GovernanceMember, row_id)
            assert row.status == "REMOVED"
            assert row.removed_reason == "resignation"
            assert row.removed_at is not None
        finally:
            clear_tenant()


def test_remove_post_invalid_reason_does_not_change_status(app, tenant, client):
    _seed_catalogues(app, tenant)
    _make_user(app, tenant, username="gov_r2", role_name="tenant_admin")
    target_id = _make_user(app, tenant, username="target4", role_name="teller")

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code="BOARD",
                position_code="MEMBER",
                person_user_id=target_id,
                term_start=dt.date(2026, 1, 1),
                appointment_source="ELECTED",
            )
            db.session.add(row)
            db.session.commit()
            row_id = row.id
        finally:
            clear_tenant()

    _login_as(client, tenant["slug"], "gov_r2")
    r = client.post(
        f"/governance/{row_id}/remove",
        data={"removed_reason": "totally_invalid"},
        headers={"Host": _host(tenant)},
        follow_redirects=False,
    )
    assert r.status_code == 302

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = db.session.get(GovernanceMember, row_id)
            assert row.status == "ACTIVE"
        finally:
            clear_tenant()
