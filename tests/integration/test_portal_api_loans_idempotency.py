"""Portal loan-apply idempotency (Phase 8.5a, prerequisite for PWA queue).

Endpoint accepts OPTIONAL idempotency_key body field. When present,
replay of the same key returns 409 and the application is not
duplicated. When absent, behavior is unchanged (mobile Flutter app).
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanProduct
from app.tenants.notifications.models import SmsOutbox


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
                    "first_name": f"Idem{tag}",
                    "last_name": "Test",
                    "phone": f"07{uuid.uuid4().int % 100_000_000:08d}",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            m.status = "active"
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


def _make_loan_product(app, tenant):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"IDM-{tag}",
                name=f"Idem Loan {tag}",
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
    resp = client.post("/portal/api/login", json={"member_no": m["member_no"]})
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


def _count_apps(app, tenant, member_id):
    with app.app_context():
        with use_tenant(tenant):
            return LoanApplication.query.filter_by(member_id=member_id).count()


def test_create_with_key_ok(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "5000.00",
            "term_months": 6,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["ok"] is True
    assert _count_apps(app, tenant, m["id"]) == 1


def test_create_replay_409(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    key = uuid.uuid4().hex
    payload = {
        "product_id": pid,
        "amount": "5000.00",
        "term_months": 6,
        "idempotency_key": key,
    }
    first = client.post("/portal/api/loans", json=payload)
    assert first.status_code == 200
    assert _count_apps(app, tenant, m["id"]) == 1
    second = client.post("/portal/api/loans", json=payload)
    assert second.status_code == 409
    assert second.get_json()["error"] == "idempotency_conflict"
    assert _count_apps(app, tenant, m["id"]) == 1


def test_create_without_key_backward_compat(app, tenant, client, sms_enabled):
    """Mobile Flutter app does not send the key; must keep working."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "5000.00",
            "term_months": 6,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    assert _count_apps(app, tenant, m["id"]) == 1


def test_queue_payload_shape(app, tenant, client, sms_enabled):
    """The exact JSON shape the PWA queue sends: product_id, amount,
    term_months, purpose, idempotency_key. The JS remaps from the
    form's requested_amount / requested_term_months to the API's
    amount / term_months. This test pins the contract between
    portal-pwa.js and the API so a rename on either side breaks a
    test, not a member's queued application.
    """
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "5000.00",
            "term_months": 6,
            "purpose": None,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["ok"] is True
    assert _count_apps(app, tenant, m["id"]) == 1
