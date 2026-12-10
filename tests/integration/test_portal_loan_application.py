"""Portal loan application (Phase 8.2.1, ADR-0050 R4).

Tests the draft-create path only. Guarantor nomination (8.2.2) and
SMS consent (8.2.3) are separate sub-phases.
"""

import datetime as dt
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanProduct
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
                    "first_name": f"Loan{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            # Loan application requires an active member. MemberService.create
            # defaults to 'draft'; bypass the service transition here because
            # (a) production portal members are always active (OTP credentials
            # aren't issued to draft members) and (b) the transition itself is
            # covered by test_member_transitions.py, not this file.
            m.status = "active"
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


def _make_loan_product(
    app,
    tenant,
    *,
    max_savings_multiple=Decimal("0.00"),
    max_amount=Decimal("500000.00"),
    min_amount=Decimal("1000.00"),
):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"TEST-{tag}",
                name=f"Test Loan {tag}",
                interest_method="flat",
                interest_rate=Decimal("10.0"),
                min_amount=min_amount,
                max_amount=max_amount,
                min_term_months=1,
                max_term_months=12,
                max_savings_multiple=max_savings_multiple,
                requires_guarantors=0,
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return lp.id


def _ensure_savings_product(app, tenant):
    from app.tenants.savings.models import SavingsProduct

    with app.app_context():
        with use_tenant(tenant):
            if SavingsProduct.query.first() is not None:
                return
            from app.core.tenancy.provisioning import _seed_default_savings_products

            _seed_default_savings_products(tenant["id"])
            db.session.commit()


def _make_savings_account(app, tenant, member_id, balance):
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    _ensure_savings_product(app, tenant)
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            product = SavingsProduct.query.first()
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


def test_apply_form_renders_with_products(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    _make_loan_product(app, tenant, max_savings_multiple=Decimal("0.00"))

    resp = client.get("/portal/loans/new")
    assert resp.status_code == 200
    assert b"Apply for a loan" in resp.data
    assert b"Loan product" in resp.data
    assert b"Product limits" in resp.data


def test_apply_creates_draft(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_loan_product(app, tenant, max_savings_multiple=Decimal("0.00"))

    resp = client.post(
        "/portal/loans/new",
        data={
            "product_id": pid,
            "requested_amount": "25000.00",
            "requested_term_months": "6",
            "purpose": "Stock",
            "submit": "Submit application",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/portal/loans" in resp.headers["Location"]

    with app.app_context():
        with use_tenant(tenant):
            apps = LoanApplication.query.filter_by(member_id=m["id"]).all()
            assert len(apps) == 1
            assert apps[0].status == "draft"
            assert apps[0].requested_amount == Decimal("25000.00")
            assert apps[0].purpose == "Stock"


def test_apply_rejects_below_product_min(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_loan_product(
        app,
        tenant,
        min_amount=Decimal("10000.00"),
        max_savings_multiple=Decimal("0.00"),
    )

    resp = client.post(
        "/portal/loans/new",
        data={
            "product_id": pid,
            "requested_amount": "500.00",
            "requested_term_months": "6",
            "submit": "Submit application",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200  # re-renders form with flash
    assert (
        b"below" in resp.data.lower()
        or b"minimum" in resp.data.lower()
        or b"amount" in resp.data.lower()
    )

    with app.app_context():
        with use_tenant(tenant):
            assert LoanApplication.query.filter_by(member_id=m["id"]).count() == 0


def test_apply_rejects_above_savings_cap(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    _make_savings_account(app, tenant, m["id"], balance=Decimal("10000.00"))
    pid = _make_loan_product(
        app,
        tenant,
        max_savings_multiple=Decimal("2.00"),
        max_amount=Decimal("500000.00"),
    )

    # 10000 savings * 2 = 20000 cap; request 30000
    resp = client.post(
        "/portal/loans/new",
        data={
            "product_id": pid,
            "requested_amount": "30000.00",
            "requested_term_months": "6",
            "submit": "Submit application",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200
    with app.app_context():
        with use_tenant(tenant):
            assert LoanApplication.query.filter_by(member_id=m["id"]).count() == 0


def test_apply_warns_when_no_products(app, tenant, client, sms_enabled):
    _login(app, tenant, client, sms_enabled)
    # No products created

    resp = client.get("/portal/loans/new", follow_redirects=False)
    assert resp.status_code == 302
    assert "/portal/loans" in resp.headers["Location"]


def test_loans_page_shows_draft(app, tenant, client, sms_enabled):
    _ = _login(app, tenant, client, sms_enabled)
    pid = _make_loan_product(app, tenant, max_savings_multiple=Decimal("0.00"))
    client.post(
        "/portal/loans/new",
        data={
            "product_id": pid,
            "requested_amount": "25000.00",
            "requested_term_months": "6",
            "submit": "Submit application",
        },
    )

    resp = client.get("/portal/loans")
    assert resp.status_code == 200
    assert b"Applications" in resp.data
    assert b"draft" in resp.data
    assert b"Apply for a loan" in resp.data
