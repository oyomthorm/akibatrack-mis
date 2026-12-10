"""Portal data routes (Phase 8.1 step 4).

Six tests covering the auth gate and rendering. The sample data is
deliberately empty - the point is that the routes render for an
authenticated member and redirect for an anonymous one. Tests that
populate savings/shares/loans belong in step 5.
"""

import datetime as dt
import uuid

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import MemberOtp
from app.tenants.notifications.models import SmsOutbox


def _make_member(app, tenant):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.organization.services.branch_service import BranchService

    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            BranchService.ensure_default()
            branch = Branch.query.filter_by(tenant_id=tid).first()
            m = MemberService.create(
                tenant_id=tid,
                actor_id=None,
                data={
                    "first_name": f"P4{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


@pytest.fixture
def sms_enabled(app, tenant):
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                TenantFeatureFlag(
                    flag="sms_notifications",
                    enabled=True,
                )
            )
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).delete()
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)


@pytest.fixture
def client(app):
    return app.test_client()


def _login(app, tenant, client, sms_enabled):
    m = _make_member(app, tenant)
    client.get(f"/portal/login?__tenant={tenant['slug']}")
    client.post("/portal/login", data={"member_no": m["member_no"], "submit": "Send code"})
    with app.app_context():
        with use_tenant(tenant):
            row = (
                SmsOutbox.query.filter_by(template_code="member_otp")
                .order_by(SmsOutbox.id.desc())
                .first()
            )
            code = row.context_json["code"]
    client.post("/portal/verify", data={"code": code, "submit": "Sign in"})
    return m


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_all_data_routes_require_auth(client, tenant):
    """Anonymous users must be redirected to /portal/login."""
    client.get(f"/portal/login?__tenant={tenant['slug']}")
    for path in ["/portal/", "/portal/savings", "/portal/shares", "/portal/loans"]:
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 302, f"{path} should require auth"
        assert "/portal/login" in resp.headers["Location"]


def test_dashboard_renders_for_logged_in(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/")
    assert resp.status_code == 200
    assert m["member_no"].encode() in resp.data
    # Tiles present
    assert b"Savings accounts" in resp.data
    assert b"Share accounts" in resp.data
    assert b"Loans" in resp.data


def test_nav_links_present(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/")
    assert resp.status_code == 200
    assert b"/portal/savings" in resp.data
    assert b"/portal/shares" in resp.data
    assert b"/portal/loans" in resp.data


def test_savings_renders_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/savings")
    assert resp.status_code == 200
    assert b"No savings accounts yet" in resp.data


def test_shares_renders_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/shares")
    assert resp.status_code == 200
    assert b"No share accounts yet" in resp.data


def test_loans_renders_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/loans")
    assert resp.status_code == 200
    # Post-8.2.1 template splits "Applications" and "Loans" sections
    assert b"No applications yet" in resp.data
    assert b"No disbursed loans yet" in resp.data
    assert b"Apply for a loan" in resp.data
