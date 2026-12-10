"""Portal savings transaction history -- read-only, ownership-scoped."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.notifications.models import SmsOutbox
from app.tenants.savings.models import SavingsProduct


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
                    "first_name": f"Sav{tag}",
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


def _make_savings_account(app, tenant, member_id):
    from app.tenants.savings.services import account_service

    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            sp = SavingsProduct(
                tenant_id=tenant["id"],
                code=f"SHP-{tag}",
                name=f"Sav {tag}",
                interest_method="flat",
                interest_rate=Decimal("0.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(sp)
            db.session.flush()
            acct = account_service.open_account(
                member_id=member_id,
                product_id=sp.id,
            )
            db.session.commit()
            return {"id": acct.id, "account_no": acct.account_no}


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


def test_savings_transactions_ok(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    acct = _make_savings_account(app, tenant, m["id"])

    resp = client.get(f"/portal/api/savings/{acct['id']}/transactions")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["ok"] is True
    assert body["account"]["id"] == acct["id"]
    assert body["account"]["account_no"] == acct["account_no"]
    assert isinstance(body["transactions"], list)
    assert body["transactions"] == []


def test_savings_transactions_with_deposit(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    acct = _make_savings_account(app, tenant, m["id"])

    from app.tenants.savings.services import transaction_service

    with app.app_context():
        with use_tenant(tenant):
            transaction_service.deposit(
                account_id=acct["id"],
                amount=Decimal("500.00"),
                actor_id=None,
            )
            db.session.commit()

    resp = client.get(f"/portal/api/savings/{acct['id']}/transactions")
    assert resp.status_code == 200
    body = resp.get_json()
    assert len(body["transactions"]) == 1
    txn = body["transactions"][0]
    assert txn["kind"] == "deposit"
    assert txn["amount"] == "500.00"
    assert txn["balance_after"] == "500.00"


def test_savings_transactions_other_member_404(app, tenant, client, sms_enabled):
    m1 = _make_member(app, tenant)
    acct = _make_savings_account(app, tenant, m1["id"])
    m2 = _login(app, tenant, client)
    assert m2["id"] != m1["id"]

    resp = client.get(f"/portal/api/savings/{acct['id']}/transactions")
    assert resp.status_code == 404


def test_savings_list_has_id_field(app, tenant, client, sms_enabled):
    """The mobile tap handler needs id on each account row."""
    m = _login(app, tenant, client)
    _make_savings_account(app, tenant, m["id"])

    resp = client.get("/portal/api/savings")
    assert resp.status_code == 200
    body = resp.get_json()
    assert len(body["accounts"]) >= 1
    for acc in body["accounts"]:
        assert "id" in acc, f"account row missing 'id': {acc}"
        assert isinstance(acc["id"], int)
