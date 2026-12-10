"""Portal guarantor nomination (Phase 8.2.2, ADR-0050 section 3.2)."""

import datetime as dt
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanGuarantor, LoanProduct
from app.tenants.notifications.models import SmsOutbox


def _make_member(app, tenant, tag=None, status="active"):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.organization.services.branch_service import BranchService

    tid = tenant["id"]
    tag = tag or uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            BranchService.ensure_default()
            branch = Branch.query.filter_by(tenant_id=tid).first()
            m = MemberService.create(
                tenant_id=tid,
                actor_id=None,
                data={
                    "first_name": f"Guar{tag}",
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
            db.session.add(
                SavingsAccount(
                    tenant_id=tenant["id"],
                    member_id=member_id,
                    product_id=product.id,
                    account_no=f"SAV-{tag}",
                    opened_at=datetime.now(UTC),
                    balance=balance,
                )
            )
            db.session.commit()


def _make_product(app, tenant):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"GT-{tag}",
                name=f"Guar Test {tag}",
                interest_method="flat",
                interest_rate=Decimal("10.0"),
                min_amount=Decimal("1000.00"),
                max_amount=Decimal("500000.00"),
                min_term_months=1,
                max_term_months=12,
                max_savings_multiple=Decimal("0.00"),
                requires_guarantors=1,
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return lp.id


def _make_draft_application(app, tenant, member_id, product_id):
    with app.app_context():
        with use_tenant(tenant):
            a = LoanApplication(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("25000.00"),
                requested_term_months=6,
                purpose="Test",
                status="draft",
            )
            db.session.add(a)
            db.session.commit()
            return a.id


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


def test_detail_page_renders(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    resp = client.get(f"/portal/applications/{app_id}")
    assert resp.status_code == 200
    assert b"Application summary" in resp.data
    assert b"Guarantors" in resp.data
    assert b"Add guarantor" in resp.data


def test_add_guarantor_happy_path(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    guarantor = _make_member(app, tenant)
    _make_savings_account(app, tenant, guarantor["id"], Decimal("50000.00"))

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": guarantor["member_no"],
            "pledged_amount": "25000.00",
            "submit": "Add guarantor",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302

    with app.app_context():
        with use_tenant(tenant):
            rows = LoanGuarantor.query.filter_by(application_id=app_id).all()
            assert len(rows) == 1
            assert rows[0].member_id == guarantor["id"]
            assert rows[0].pledged_amount == Decimal("25000.00")
            assert rows[0].status == "proposed"


def test_add_guarantor_unknown_member(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": "MBR-NOT-REAL",
            "pledged_amount": "25000.00",
            "submit": "Add guarantor",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        with use_tenant(tenant):
            assert LoanGuarantor.query.filter_by(application_id=app_id).count() == 0


def test_add_self_as_guarantor_rejected(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)
    _make_savings_account(app, tenant, m["id"], Decimal("50000.00"))

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": m["member_no"],
            "pledged_amount": "10000.00",
            "submit": "Add guarantor",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        with use_tenant(tenant):
            assert LoanGuarantor.query.filter_by(application_id=app_id).count() == 0


def test_add_guarantor_pledge_exceeds_savings(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    guarantor = _make_member(app, tenant)
    _make_savings_account(app, tenant, guarantor["id"], Decimal("5000.00"))

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": guarantor["member_no"],
            "pledged_amount": "25000.00",  # > 5000 savings
            "submit": "Add guarantor",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        with use_tenant(tenant):
            assert LoanGuarantor.query.filter_by(application_id=app_id).count() == 0


def test_remove_guarantor(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    guarantor = _make_member(app, tenant)
    _make_savings_account(app, tenant, guarantor["id"], Decimal("50000.00"))
    client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": guarantor["member_no"],
            "pledged_amount": "10000.00",
            "submit": "Add guarantor",
        },
    )
    with app.app_context():
        with use_tenant(tenant):
            gid = LoanGuarantor.query.filter_by(application_id=app_id).first().id

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors/{gid}/remove",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        with use_tenant(tenant):
            assert LoanGuarantor.query.filter_by(application_id=app_id).count() == 0


def test_cross_member_404(app, tenant, client, sms_enabled):
    """Member A cannot view or act on member B's application."""
    m = _login(app, tenant, client, sms_enabled)
    other = _make_member(app, tenant)  # B (not logged in as B)
    pid = _make_product(app, tenant)
    other_app_id = _make_draft_application(app, tenant, other["id"], pid)

    resp = client.get(f"/portal/applications/{other_app_id}")
    assert resp.status_code == 404

    resp = client.post(
        f"/portal/applications/{other_app_id}/guarantors",
        data={"member_no": m["member_no"], "pledged_amount": "10000.00"},
        follow_redirects=False,
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Consent controller (Phase 8.2.3, ADR-0050 R7 D3 + D4)
# ---------------------------------------------------------------------------


def _make_proposed_guarantor_with_token(app, tenant):
    from app.tenants.loans.models import LoanApplication
    from app.tenants.loans.services import guarantor_service
    from app.tenants.loans.services.guarantor_consent_service import (
        GuarantorConsentService,
    )

    applicant = _make_member(app, tenant)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, applicant["id"], pid)
    guarantor = _make_member(app, tenant)
    _make_savings_account(app, tenant, guarantor["id"], Decimal("50000.00"))

    with app.app_context():
        with use_tenant(tenant):
            application = db.session.get(LoanApplication, app_id)
            g = guarantor_service.add(
                application,
                member_id=guarantor["id"],
                pledged_amount=Decimal("25000.00"),
                actor_id=None,
            )
            plaintext, token_row = GuarantorConsentService.issue_for(g)
            return {
                "applicant": applicant,
                "guarantor": guarantor,
                "application_id": app_id,
                "guarantor_id": g.id,
                "token": plaintext,
                "token_id": token_row.id,
            }


def test_consent_view_renders_fresh(app, tenant, client):
    ctx = _make_proposed_guarantor_with_token(app, tenant)
    resp = client.get(f"/portal/guarantor/{ctx['token']}?__tenant={tenant['slug']}")
    assert resp.status_code == 200
    assert b"Guarantee" in resp.data
    assert b"Accept" in resp.data
    assert b"Decline" in resp.data


def test_consent_view_unknown_token(app, tenant, client):
    resp = client.get(f"/portal/guarantor/bogus-token?__tenant={tenant['slug']}")
    assert resp.status_code == 404


def test_consent_accept_transitions_status(app, tenant, client):
    ctx = _make_proposed_guarantor_with_token(app, tenant)
    resp = client.post(
        f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}",
    )
    assert resp.status_code == 200
    assert b"accepted" in resp.data.lower()

    with app.app_context():
        with use_tenant(tenant):
            g = db.session.get(LoanGuarantor, ctx["guarantor_id"])
            assert g.status == "accepted"


def test_consent_decline_transitions_status(app, tenant, client):
    ctx = _make_proposed_guarantor_with_token(app, tenant)
    resp = client.post(
        f"/portal/guarantor/{ctx['token']}/decline?__tenant={tenant['slug']}",
    )
    assert resp.status_code == 200
    assert b"declined" in resp.data.lower()

    with app.app_context():
        with use_tenant(tenant):
            g = db.session.get(LoanGuarantor, ctx["guarantor_id"])
            assert g.status == "declined"


def test_consent_accept_twice_is_idempotent(app, tenant, client):
    ctx = _make_proposed_guarantor_with_token(app, tenant)
    url = f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}"
    r1 = client.post(url)
    r2 = client.post(url)
    assert r1.status_code == 200
    assert r2.status_code == 200


def test_consent_accept_after_decline_conflicts(app, tenant, client):
    ctx = _make_proposed_guarantor_with_token(app, tenant)
    client.post(f"/portal/guarantor/{ctx['token']}/decline?__tenant={tenant['slug']}")
    resp = client.post(
        f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}",
    )
    assert resp.status_code == 409


def test_consent_expired_token_returns_410(app, tenant, client):
    from datetime import UTC, datetime, timedelta

    from app.tenants.loans.models import GuarantorConsentToken

    ctx = _make_proposed_guarantor_with_token(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            row = db.session.get(GuarantorConsentToken, ctx["token_id"])
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db.session.commit()

    resp = client.get(f"/portal/guarantor/{ctx['token']}?__tenant={tenant['slug']}")
    # GET view renders "expired" with 200 (it's a human-readable page).
    # POST returns 410 per D4.
    assert resp.status_code == 200
    assert b"expired" in resp.data.lower()

    resp_post = client.post(
        f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}",
    )
    assert resp_post.status_code == 410


def test_add_guarantor_enqueues_consent_sms(app, tenant, client, sms_enabled):
    """Adding a guarantor enqueues a critical consent SMS (R7 D6)."""
    m = _login(app, tenant, client, sms_enabled)
    pid = _make_product(app, tenant)
    app_id = _make_draft_application(app, tenant, m["id"], pid)

    guarantor = _make_member(app, tenant)
    _make_savings_account(app, tenant, guarantor["id"], Decimal("50000.00"))

    resp = client.post(
        f"/portal/applications/{app_id}/guarantors",
        data={
            "member_no": guarantor["member_no"],
            "pledged_amount": "25000.00",
            "submit": "Add guarantor",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302

    with app.app_context():
        with use_tenant(tenant):
            rows = SmsOutbox.query.filter_by(template_code="guarantor_consent").all()
            assert len(rows) == 1, f"expected 1 consent SMS, got {len(rows)}"
            row = rows[0]
            assert row.critical is True
            assert row.recipient_member_id == guarantor["id"]
            assert row.status == "pending", f"expected pending, got {row.status}"
            ctx = row.context_json
            for key in ("applicant_name", "consent_url", "expires_days"):
                assert key in ctx, f"context missing {key!r}"
            assert "/portal/guarantor/" in ctx["consent_url"]
            assert ctx["expires_days"] == "7"


# ---------------------------------------------------------------------------
# Auto-submit on final accept (ADR-0050 R7 D5)
# ---------------------------------------------------------------------------


def test_accept_submits_when_all_accepted(app, tenant, client):
    """Accepting the final required guarantor auto-submits the draft."""
    ctx = _make_proposed_guarantor_with_token(app, tenant)  # requires_guarantors=1

    with app.app_context():
        with use_tenant(tenant):
            app_obj = db.session.get(LoanApplication, ctx["application_id"])
            assert app_obj.status == "draft", "setup error: expected draft before accept"

    resp = client.post(
        f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}",
    )
    assert resp.status_code == 200

    with app.app_context():
        with use_tenant(tenant):
            app_obj = db.session.get(LoanApplication, ctx["application_id"])
            assert (
                app_obj.status == "submitted"
            ), f"expected submitted after final accept, got {app_obj.status}"
            assert app_obj.submitted_at is not None
            assert app_obj.snapshot is not None
            g = db.session.get(LoanGuarantor, ctx["guarantor_id"])
            assert g.status == "accepted"


def test_accept_does_not_submit_when_more_pending(app, tenant, client):
    """Partial acceptance leaves the application in draft.

    A single accept against requires_guarantors=2 is a shortfall, not
    a veto. The guarantor's consent is durable; the application simply
    waits for the second acceptance.
    """
    ctx = _make_proposed_guarantor_with_token(app, tenant)

    # Bump the product so one accept is insufficient
    with app.app_context():
        with use_tenant(tenant):
            app_obj = db.session.get(LoanApplication, ctx["application_id"])
            product = db.session.get(LoanProduct, app_obj.product_id)
            product.requires_guarantors = 2
            db.session.commit()

    resp = client.post(
        f"/portal/guarantor/{ctx['token']}/accept?__tenant={tenant['slug']}",
    )
    assert resp.status_code == 200

    with app.app_context():
        with use_tenant(tenant):
            app_obj = db.session.get(LoanApplication, ctx["application_id"])
            assert (
                app_obj.status == "draft"
            ), f"expected draft with 1/2 accepted, got {app_obj.status}"
            g = db.session.get(LoanGuarantor, ctx["guarantor_id"])
            assert g.status == "accepted"
