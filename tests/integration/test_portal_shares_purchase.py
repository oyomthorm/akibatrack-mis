"""Portal shares purchase -- money movement, idempotency, ownership."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.notifications.models import SmsOutbox
from app.tenants.shares.models import ShareProduct


@pytest.fixture
def client(app):
    return app.test_client()


def _prime(client, tenant):
    client.get(f"/portal/login?__tenant={tenant['slug']}")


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
                    "first_name": f"Api{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            m.status = "active"
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


def _make_share_account(app, tenant, member_id):
    from app.tenants.shares.services import account_service

    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            sp = ShareProduct(
                tenant_id=tenant["id"],
                code=f"SP-{tag}",
                name=f"Share {tag}",
                par_value=Decimal("100.00"),
                minimum_shares=0,
                active=True,
            )
            db.session.add(sp)
            db.session.flush()
            acct = account_service.get_or_create_account(
                member_id=member_id,
                product_id=sp.id,
            )
            db.session.commit()
            return {"id": acct.id, "product_id": sp.id, "par_value": "100.00"}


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


def _login(app, tenant, client):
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


@pytest.fixture
def sms_enabled(app, tenant):
    """Enable sms_notifications, preserve prior state on teardown.

    The prior teardown did a blanket .delete(), which (a) discarded any
    pre-existing flag state and (b) if tenant_feature_flags is not fully
    RLS-scoped, could wipe rows for other tenants. Save-and-restore is
    idempotent across test runs and safe for a shared dev DB.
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


def _shares_held(app, tenant, account_id):
    from app.tenants.shares.models import ShareAccount

    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(ShareAccount, account_id).shares_held


# ===========================================================================
# Tests
# ===========================================================================


def test_purchase_ok(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    acct = _make_share_account(app, tenant, m["id"])
    key = uuid.uuid4().hex

    resp = client.post(
        "/portal/api/shares/purchase",
        json={
            "account_id": acct["id"],
            "shares": 5,
            "idempotency_key": key,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["ok"] is True
    assert body["transaction"]["shares"] == 5
    assert body["transaction"]["amount"] == "500.00"
    assert body["account"]["shares_held"] == 5
    assert _shares_held(app, tenant, acct["id"]) == 5


def test_purchase_missing_key_400(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    acct = _make_share_account(app, tenant, m["id"])

    resp = client.post(
        "/portal/api/shares/purchase",
        json={
            "account_id": acct["id"],
            "shares": 5,
        },
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "missing_idempotency_key"


def test_purchase_replay_409_shares_unchanged(app, tenant, client, sms_enabled):
    """Money-duplication regression: replay must not double-purchase."""
    m = _login(app, tenant, client)
    acct = _make_share_account(app, tenant, m["id"])
    key = uuid.uuid4().hex
    payload = {
        "account_id": acct["id"],
        "shares": 3,
        "idempotency_key": key,
    }

    first = client.post("/portal/api/shares/purchase", json=payload)
    assert first.status_code == 200
    assert _shares_held(app, tenant, acct["id"]) == 3

    second = client.post("/portal/api/shares/purchase", json=payload)
    assert second.status_code == 409
    assert second.get_json()["error"] == "idempotency_conflict"
    assert _shares_held(app, tenant, acct["id"]) == 3


def test_purchase_other_members_account_404(app, tenant, client, sms_enabled):
    m1 = _make_member(app, tenant)
    acct = _make_share_account(app, tenant, m1["id"])
    # Different member logs in
    m2 = _login(app, tenant, client)
    assert m2["id"] != m1["id"]

    resp = client.post(
        "/portal/api/shares/purchase",
        json={
            "account_id": acct["id"],
            "shares": 1,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 404


def test_purchase_zero_shares_422(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    acct = _make_share_account(app, tenant, m["id"])

    resp = client.post(
        "/portal/api/shares/purchase",
        json={
            "account_id": acct["id"],
            "shares": 0,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"] == "invalid_shares"
