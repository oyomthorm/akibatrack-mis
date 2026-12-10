"""Portal auth + session flow (ADR-0050 R1.2, R3.1-R3.3, Phase 8.1 step 3).

End-to-end: GET login form -> POST member_no -> GET verify form ->
POST code -> session -> GET dashboard. Plus error paths:
anti-enumeration, missing pending, wrong code, expired session,
logout.

Tests use `?__tenant=<slug>` to force dev resolution. CSRF is off
in env=test.
"""

import datetime as dt
import uuid
from datetime import UTC, datetime, timedelta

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
                    "first_name": f"Portal{tag}",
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
def anon_client(app):
    return app.test_client()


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


def _get_code(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            row = (
                SmsOutbox.query.filter_by(template_code="member_otp")
                .order_by(SmsOutbox.id.desc())
                .first()
            )
            assert row is not None, "no member_otp SMS enqueued"
            return row.context_json["code"]


def _prime_tenant(anon_client, tenant):
    anon_client.get(f"/portal/login?__tenant={tenant['slug']}")


def test_login_get_anonymous_renders_form(anon_client, tenant):
    resp = anon_client.get(f"/portal/login?__tenant={tenant['slug']}")
    assert resp.status_code == 200
    assert b"Member sign-in" in resp.data
    assert b"Send code" in resp.data


def test_login_post_known_member_creates_otp(app, tenant, anon_client, sms_enabled):
    m = _make_member(app, tenant)
    _prime_tenant(anon_client, tenant)
    resp = anon_client.post(
        "/portal/login",
        data={"member_no": m["member_no"], "submit": "Send code"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/portal/verify" in resp.headers["Location"]

    with app.app_context():
        with use_tenant(tenant):
            assert MemberOtp.query.filter_by(member_id=m["id"]).count() == 1
            outbox = SmsOutbox.query.filter_by(template_code="member_otp").first()
            assert outbox is not None
            assert outbox.critical is True


def test_login_post_unknown_member_no_oracle(app, tenant, anon_client, sms_enabled):
    _prime_tenant(anon_client, tenant)
    resp = anon_client.post(
        "/portal/login",
        data={"member_no": "MBR-NOT-REAL", "submit": "Send code"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/portal/verify" in resp.headers["Location"]

    with app.app_context():
        with use_tenant(tenant):
            assert MemberOtp.query.count() == 0
            assert SmsOutbox.query.filter_by(template_code="member_otp").count() == 0


def test_verify_get_without_pending_redirects(anon_client, tenant):
    _prime_tenant(anon_client, tenant)
    resp = anon_client.get("/portal/verify", follow_redirects=False)
    assert resp.status_code == 302
    assert "/portal/login" in resp.headers["Location"]


def test_verify_post_valid_code_sets_session(app, tenant, anon_client, sms_enabled):
    m = _make_member(app, tenant)
    _prime_tenant(anon_client, tenant)
    anon_client.post("/portal/login", data={"member_no": m["member_no"], "submit": "Send code"})
    code = _get_code(app, tenant)

    resp = anon_client.post(
        "/portal/verify",
        data={"code": code, "submit": "Sign in"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/portal/")

    with anon_client.session_transaction() as sess:
        assert sess.get("portal_member_id") == m["id"]
        assert sess.get("portal_expires_at") is not None
        assert sess.get("portal_pending_member_no") is None


def test_verify_post_wrong_code_stays(app, tenant, anon_client, sms_enabled):
    m = _make_member(app, tenant)
    _prime_tenant(anon_client, tenant)
    anon_client.post("/portal/login", data={"member_no": m["member_no"], "submit": "Send code"})
    code = _get_code(app, tenant)
    wrong = "000000" if code != "000000" else "111111"

    resp = anon_client.post(
        "/portal/verify",
        data={"code": wrong, "submit": "Sign in"},
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert b"invalid or has expired" in resp.data

    with app.app_context():
        with use_tenant(tenant):
            row = MemberOtp.query.filter_by(member_id=m["id"]).first()
            assert row.attempts == 1


def test_dashboard_requires_auth(anon_client, tenant):
    _prime_tenant(anon_client, tenant)
    resp = anon_client.get("/portal/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/portal/login" in resp.headers["Location"]


def test_dashboard_renders_with_valid_session(app, tenant, anon_client, sms_enabled):
    m = _make_member(app, tenant)
    _prime_tenant(anon_client, tenant)
    anon_client.post("/portal/login", data={"member_no": m["member_no"], "submit": "Send code"})
    code = _get_code(app, tenant)
    anon_client.post("/portal/verify", data={"code": code, "submit": "Sign in"})

    resp = anon_client.get("/portal/")
    assert resp.status_code == 200
    assert m["member_no"].encode() in resp.data


def test_logout_clears_session(app, tenant, anon_client, sms_enabled):
    m = _make_member(app, tenant)
    _prime_tenant(anon_client, tenant)
    anon_client.post("/portal/login", data={"member_no": m["member_no"], "submit": "Send code"})
    code = _get_code(app, tenant)
    anon_client.post("/portal/verify", data={"code": code, "submit": "Sign in"})

    resp = anon_client.post("/portal/logout", follow_redirects=False)
    assert resp.status_code == 302
    assert "/portal/login" in resp.headers["Location"]

    with anon_client.session_transaction() as sess:
        assert sess.get("portal_member_id") is None

    resp = anon_client.get("/portal/", follow_redirects=False)
    assert resp.status_code == 302


def test_expired_session_clears_and_redirects(app, tenant, anon_client):
    _prime_tenant(anon_client, tenant)
    with anon_client.session_transaction() as sess:
        sess["portal_member_id"] = 99999
        sess["portal_expires_at"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()

    resp = anon_client.get("/portal/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/portal/login" in resp.headers["Location"]

    with anon_client.session_transaction() as sess:
        assert sess.get("portal_member_id") is None
        assert sess.get("portal_expires_at") is None
