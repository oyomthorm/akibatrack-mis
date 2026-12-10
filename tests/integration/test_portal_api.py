"""Portal JSON bridge (ADR-0050 R6, sub-phase 8.1-era preview)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanProduct
from app.tenants.notifications.models import SmsOutbox


def _make_member(app, tenant, status="active"):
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
                    "first_name": f"Api{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            m.status = status
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


def _make_product(app, tenant):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"AP-{tag}",
                name=f"API Test {tag}",
                interest_method="flat",
                interest_rate=Decimal("10.0"),
                min_amount=Decimal("1000.00"),
                max_amount=Decimal("500000.00"),
                min_term_months=1,
                max_term_months=24,
                max_savings_multiple=Decimal("0.00"),
                requires_guarantors=0,
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return lp.id


@pytest.fixture
def sms_enabled(app, tenant):
    """Enable sms_notifications, preserve prior state on teardown.

    Save-and-restore is idempotent across test runs and safe for a shared
    dev DB. The prior teardown did a blanket .delete(), which could wipe
    flag rows for every tenant if tenant_feature_flags is not fully
    RLS-scoped or the fixture ran outside use_tenant for any reason.
    """
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            prior = TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).first()
            if prior is None:
                db.session.add(
                    TenantFeatureFlag(
                        flag="sms_notifications",
                        enabled=True,
                    )
                )
                db.session.commit()
                _created = True
                _prior_enabled = None
            else:
                _created = False
                _prior_enabled = prior.enabled
                if not prior.enabled:
                    prior.enabled = True
                    db.session.commit()
    with app.app_context():
        from flask import g

        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            if _created:
                TenantFeatureFlag.query.filter_by(
                    flag="sms_notifications",
                ).delete()
            else:
                row = TenantFeatureFlag.query.filter_by(
                    flag="sms_notifications",
                ).first()
                if row is not None and _prior_enabled is not None:
                    row.enabled = _prior_enabled
            db.session.commit()
    with app.app_context():
        from flask import g

        g.pop("_feature_flags_cache", None)


@pytest.fixture
def client(app):
    return app.test_client()


def _prime(client, tenant):
    """Set __dev_tenant in the client session with a bootstrap GET."""
    client.get(f"/portal/login?__tenant={tenant['slug']}")


def _get_otp(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            row = (
                SmsOutbox.query.filter_by(template_code="member_otp")
                .order_by(SmsOutbox.id.desc())
                .first()
            )
            assert row is not None
            return row.context_json["code"]


def _login(app, tenant, client, sms_enabled):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    resp = client.post(
        "/portal/api/login",
        json={"member_no": m["member_no"]},
    )
    assert resp.status_code == 200
    code = _get_otp(app, tenant)
    resp = client.post("/portal/api/verify", json={"code": code})
    assert resp.status_code == 200
    return m


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def test_login_known_member(app, tenant, client, sms_enabled):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    resp = client.post("/portal/api/login", json={"member_no": m["member_no"]})
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    with app.app_context():
        with use_tenant(tenant):
            assert SmsOutbox.query.filter_by(template_code="member_otp").count() == 1


def test_login_unknown_member_silent(app, tenant, client, sms_enabled):
    _prime(client, tenant)
    resp = client.post("/portal/api/login", json={"member_no": "MBR-NOT-REAL"})
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    with app.app_context():
        with use_tenant(tenant):
            assert SmsOutbox.query.filter_by(template_code="member_otp").count() == 0


def test_login_requires_json(app, tenant, client, sms_enabled):
    _prime(client, tenant)
    resp = client.post("/portal/api/login", data={"member_no": "X"})
    assert resp.status_code == 415


def test_login_missing_member_no(app, tenant, client, sms_enabled):
    _prime(client, tenant)
    resp = client.post("/portal/api/login", json={})
    assert resp.status_code == 400


def test_verify_valid_code(app, tenant, client, sms_enabled):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    client.post("/portal/api/login", json={"member_no": m["member_no"]})
    code = _get_otp(app, tenant)
    resp = client.post("/portal/api/verify", json={"code": code})
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    assert resp.json["member"]["member_no"] == m["member_no"]


def test_verify_invalid_code(app, tenant, client, sms_enabled):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    client.post("/portal/api/login", json={"member_no": m["member_no"]})
    real = _get_otp(app, tenant)
    wrong = "000000" if real != "000000" else "111111"
    resp = client.post("/portal/api/verify", json={"code": wrong})
    assert resp.status_code == 401
    assert resp.json["error"] == "invalid_code"


def test_verify_without_pending(app, tenant, client, sms_enabled):
    _prime(client, tenant)
    resp = client.post("/portal/api/verify", json={"code": "123456"})
    assert resp.status_code == 401
    assert resp.json["error"] == "no_pending_login"


# ---------------------------------------------------------------------------
# Auth-gated data endpoints
# ---------------------------------------------------------------------------


def test_me_unauthenticated(app, tenant, client, sms_enabled):
    _prime(client, tenant)
    resp = client.get("/portal/api/me")
    assert resp.status_code == 401
    assert resp.json["error"] == "not_authenticated"


def test_me_authenticated(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/api/me")
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    assert resp.json["member"]["member_no"] == m["member_no"]
    assert "savings_count" in resp.json
    assert "loans_count" in resp.json


def test_savings_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/api/savings")
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    assert resp.json["accounts"] == []


def test_shares_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/api/shares")
    assert resp.status_code == 200
    assert resp.json["accounts"] == []


def test_loans_empty(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.get("/portal/api/loans")
    assert resp.status_code == 200
    assert resp.json["applications"] == []
    assert resp.json["loans"] == []


def test_products_returns_active(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    resp = client.get("/portal/api/products")
    assert resp.status_code == 200
    assert any(p["id"] == pid for p in resp.json["products"])


def test_apply_loan_auto_submits(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
            "purpose": "Stock",
        },
    )
    assert resp.status_code == 200
    assert resp.json["ok"] is True
    assert resp.json["submitted"] is True
    assert resp.json["warning"] is None
    assert resp.json["application"]["status"] == "submitted"

    list_resp = client.get("/portal/api/loans")
    assert len(list_resp.json["applications"]) == 1


def test_logout_clears_session(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    resp = client.post("/portal/api/logout")
    assert resp.status_code == 200
    # /me should now be 401
    resp = client.get("/portal/api/me")
    assert resp.status_code == 401


def test_login_rejects_missing_tenant(app, client):
    """No tenant resolved -> login does not attempt OTP, shows error.

    Regression for the silent-failure mode where a mistyped subdomain
    rendered the login form and said "code sent" while OtpService.send
    silently no-opped (RLS hid the member because g.tenant was None).
    """
    from sqlalchemy import text

    from app.tenants.identity.models import MemberOtp

    before = None
    with app.app_context():
        before = (
            app.extensions["sqlalchemy"]
            .session.execute(text("SELECT COALESCE(MAX(id),0) FROM member_otp"))
            .scalar()
        )

    # Host header that does not resolve to any tenant. Not in the
    # loopback rescue list (127.0.0.1 / localhost / ::1).
    resp = client.post(
        "/portal/login",
        data={"member_no": "MBR-2026-000001"},
        headers={"Host": "unconfigured.example.com"},
        follow_redirects=False,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "not configured" in body.lower() or "any SACCO" in body, body[:400]

    after = None
    with app.app_context():
        after = (
            app.extensions["sqlalchemy"]
            .session.execute(text("SELECT COALESCE(MAX(id),0) FROM member_otp"))
            .scalar()
        )

    # No OTP row created: OTP attempt was rejected before send.
    assert before == after, f"OTP row leaked: before={before} after={after}"
