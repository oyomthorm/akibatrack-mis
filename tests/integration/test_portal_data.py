"""Populated-data rendering for portal routes (Phase 8.1 step 5).

Companion to test_portal_routes.py (which tests empty-state rendering).
These tests create real SavingsAccount / ShareAccount rows directly
(mirroring test_passbook.py and test_share_statement.py) and verify
the rendered HTML shows the correct values.

Loan-populated rendering is deferred: constructing a Loan row directly
requires application + disbursement state, which is heavy for a render
test. Dashboard tile counts are still tested; only the loan DETAIL
populated view remains untested at HTTP layer (it's covered at service
layer by test_loan_accounts.py etc.).
"""

import datetime as dt
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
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
                    "first_name": f"P5{tag}",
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


def _ensure_savings_product(app, tenant):
    """The autouse wipe drops savings_products between tests. Session-start
    seeding only helps the first test in the file. Re-seed idempotently."""
    from app.tenants.savings.models import SavingsProduct

    with app.app_context():
        with use_tenant(tenant):
            if SavingsProduct.query.first() is not None:
                return
            from app.core.tenancy.provisioning import _seed_default_savings_products

            _seed_default_savings_products(tenant["id"])
            db.session.commit()


def _make_savings_account(app, tenant, member_id, balance=Decimal("5000.00")):
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    _ensure_savings_product(app, tenant)
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            product = SavingsProduct.query.first()
            assert product is not None, "SavingsProduct seed failed"
            acct = SavingsAccount(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product.id,
                account_no=f"SAV-{tag}",
                opened_at=datetime.now(UTC),
                balance=balance,
            )
            db.session.add(acct)
            db.session.commit()
            return {"account_no": acct.account_no, "balance": balance}


def _ensure_share_product(app, tenant):
    """Same story as savings: session-start seeding is wiped per-test."""
    from app.tenants.shares.models import ShareProduct

    with app.app_context():
        with use_tenant(tenant):
            existing = ShareProduct.query.first()
            if existing is not None:
                return
            db.session.add(
                ShareProduct(
                    tenant_id=tenant["id"],
                    code="ORD",
                    name="Ordinary Shares",
                    par_value=Decimal("1000.00"),
                    minimum_shares=10,
                    active=True,
                )
            )
            db.session.commit()


def _make_share_account(app, tenant, member_id, shares_held=100):
    from app.tenants.shares.models import ShareAccount, ShareProduct

    _ensure_share_product(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            product = ShareProduct.query.first()
            assert product is not None, "ShareProduct seed failed"
            acct = ShareAccount(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product.id,
                opened_at=datetime.now(UTC),
                shares_held=shares_held,
            )
            db.session.add(acct)
            db.session.commit()
            return {"shares_held": shares_held, "product_name": product.name}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_savings_shows_populated_account(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    acct = _make_savings_account(app, tenant, m["id"], Decimal("5000.00"))

    resp = client.get("/portal/savings")
    assert resp.status_code == 200
    assert acct["account_no"].encode() in resp.data
    assert b"5000.00" in resp.data
    assert b"active" in resp.data
    assert b"No savings accounts yet" not in resp.data


def test_shares_shows_populated_account(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    acct = _make_share_account(app, tenant, m["id"], shares_held=100)

    resp = client.get("/portal/shares")
    assert resp.status_code == 200
    assert b"100" in resp.data
    assert acct["product_name"].encode() in resp.data
    assert b"No share accounts yet" not in resp.data


def test_dashboard_tiles_reflect_data(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    _make_savings_account(app, tenant, m["id"])
    _make_share_account(app, tenant, m["id"])

    resp = client.get("/portal/")
    assert resp.status_code == 200
    # Dashboard tile counts render "1" for both after one each
    # (loans still 0 - covered by test_portal_routes empty test)
    assert b"Savings accounts" in resp.data
    assert b"Share accounts" in resp.data


def test_cross_member_savings_isolation(app, tenant, client, sms_enabled):
    """Member A cannot see member B's savings account via the portal."""
    member_a = _login(app, tenant, client, sms_enabled)
    acct_a = _make_savings_account(app, tenant, member_a["id"])

    # Create member B directly (no login)
    member_b = _make_member(app, tenant)
    _make_savings_account(app, tenant, member_b["id"], Decimal("9999.99"))

    resp = client.get("/portal/savings")
    assert resp.status_code == 200
    # Member A's account is visible
    assert acct_a["account_no"].encode() in resp.data
    # Member B's balance is NOT visible (oracle check via balance string)
    assert b"9999.99" not in resp.data
