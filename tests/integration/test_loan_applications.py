"""HTTP tests for /loans/applications/."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.conftest import use_tenant
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.loans.models import LoanApplication, LoanProduct
from app.tenants.members.models import Member
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


def _setup(app, tenant):
    """Create one member with savings and one loan product in `tenant`.
    Returns (member_id, product_id)."""
    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(
                    tenant_id=tenant["id"],
                    code="MAIN",
                    name="Main",
                    active=True,
                )
                db.session.add(branch)
                db.session.flush()

            member = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "App",
                    "last_name": uuid4().hex[:6],
                    "phone": f"0770{uuid4().hex[:7]}",
                    "date_of_birth": date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )

            sp = SavingsProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if sp is None:
                sp = SavingsProduct(
                    tenant_id=tenant["id"],
                    code="ORDTEST",
                    name="Ordinary",
                    interest_method="average_daily_balance",
                    interest_rate=Decimal("3.00"),
                    minimum_balance=Decimal("0.00"),
                    monthly_fee=Decimal("0.00"),
                    active=True,
                )
                db.session.add(sp)
                db.session.flush()

            db.session.add(
                SavingsAccount(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    product_id=sp.id,
                    account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                    balance=Decimal("1000000.00"),
                    interest_accrued_unposted=Decimal("0.00"),
                    last_accrual_date=date.today(),
                    status="active",
                    opened_at=datetime.now(UTC),
                )
            )

            lp = LoanProduct.query.filter_by(tenant_id=tenant["id"]).first()
            if lp is None:
                lp = LoanProduct(
                    tenant_id=tenant["id"],
                    code=f"P{uuid4().hex[:6]}",
                    name="Test Loan",
                    interest_method="flat",
                    interest_rate=Decimal("2.500000"),
                    min_amount=Decimal("10000.00"),
                    max_amount=Decimal("5000000.00"),
                    min_term_months=1,
                    max_term_months=24,
                    max_savings_multiple=Decimal("3.00"),
                    requires_guarantors=0,
                    penalty_rate_per_day=Decimal("0.500000"),
                    schedule_frequency="monthly",
                    active=True,
                )
                db.session.add(lp)
            db.session.commit()
            return member.id, lp.id


def _form_payload(member_id, product_id, **overrides):
    data = {
        "member_id": str(member_id),
        "product_id": str(product_id),
        "requested_amount": "150000.00",
        "requested_term_months": "6",
        "purpose": "Integration test",
    }
    data.update(overrides)
    return data


def test_list_renders_for_manager(http_client):
    resp = http_client.get("/loans/applications/")
    assert resp.status_code == 200


def test_new_form_renders(http_client):
    resp = http_client.get("/loans/applications/new")
    assert resp.status_code == 200
    assert b"New Loan Application" in resp.data


def test_create_commits(app, http_client, tenant):
    member_id, product_id = _setup(app, tenant)
    resp = http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            app_obj = LoanApplication.query.filter_by(
                member_id=member_id,
                product_id=product_id,
            ).first()
            assert app_obj is not None
            assert app_obj.status == "draft"


def test_detail_renders(app, http_client, tenant):
    member_id, product_id = _setup(app, tenant)
    resp = http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    location = resp.headers["Location"]
    detail = http_client.get(location)
    assert detail.status_code == 200
    assert b"Draft" in detail.data


def test_submit_transitions(app, http_client, tenant):
    member_id, product_id = _setup(app, tenant)
    resp = http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            app_obj = LoanApplication.query.first()
            app_id = app_obj.id

    resp = http_client.post(
        f"/loans/applications/{app_id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            reloaded = db.session.get(LoanApplication, app_id)
            assert reloaded.status == "submitted"
            assert reloaded.snapshot is not None


def test_withdraw_transitions(app, http_client, tenant):
    member_id, product_id = _setup(app, tenant)
    resp = http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            app_id = LoanApplication.query.first().id

    resp = http_client.post(
        f"/loans/applications/{app_id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    resp = http_client.post(
        f"/loans/applications/{app_id}/withdraw",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            reloaded = db.session.get(LoanApplication, app_id)
            assert reloaded.status == "withdrawn"


def test_teller_gets_403_on_list(app, client, tenant):
    from app.tenants.identity.models import Role, User

    with app.app_context():
        set_tenant(db.session.get(Tenant, tenant["id"]))
        try:
            role = Role.query.filter_by(name="teller", tenant_id=None).first()
            u = User(
                tenant_id=tenant["id"],
                username=f"teller-{uuid4().hex[:4]}",
                email=f"t{uuid4().hex[:4]}@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("test-password-1")
            db.session.add(u)
            db.session.commit()
            username = u.username
        finally:
            clear_tenant()

    client.post(
        "/auth/login",
        data={"username": username, "password": "test-password-1"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    resp = client.get(
        "/loans/applications/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 403


def test_application_isolated_between_tenants(app, tenant):
    """RLS: acme cannot see another tenant's applications."""
    from app.platform.tenants.models import Tenant as T
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        other = T.query.filter_by(slug="iso-apps").first()
        if other is None:
            other, _ = ProvisioningService.create(
                slug="iso-apps",
                name="Iso Apps",
                edition="sacco",
                admin_email="admin@iso-apps.ug",
                admin_password="strong-password-1",
            )
        other_dict = {"id": other.id, "slug": other.slug, "name": other.name}

        with use_tenant(other_dict):
            # Create nothing; just ensure no acme applications leak.
            count = LoanApplication.query.count()
            assert count == 0


# ---------------------------------------------------------------------------
# Phase 4 Part 3 — approval workflow
#
# These tests submit via `application_service.submit(actor_id=None)` so
# the subsequent approve is not refused by §D4 self-approval. Review and
# reject both continue through the HTTP layer to prove the routes wire
# through to the state machine.
# ---------------------------------------------------------------------------


def test_review_transitions_submitted_to_under_review(app, http_client, tenant):
    """ADR-0032 §D3 — reviewer picks the application up."""
    member_id, product_id = _setup(app, tenant)
    http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    with app.app_context():
        with use_tenant(tenant):
            app_id = LoanApplication.query.first().id

    # Submit via service with actor_id=None — review is not §D4-gated,
    # but keeping the submitter NULL makes the test independent of
    # the http_client's identity for the following approve test.
    from app.tenants.loans.services import application_service

    with app.app_context():
        with use_tenant(tenant):
            obj = db.session.get(LoanApplication, app_id)
            application_service.submit(obj, actor_id=None)

    resp = http_client.post(
        f"/loans/applications/{app_id}/review",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            assert db.session.get(LoanApplication, app_id).status == "under_review"


def test_approved_to_rejected_is_refused(app, http_client, tenant):
    """ADR-0036 §D3 — an approval is not a two-step decision."""
    member_id, product_id = _setup(app, tenant)
    http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    with app.app_context():
        with use_tenant(tenant):
            app_id = LoanApplication.query.first().id

    # Submit via service with actor_id=None so the subsequent approve
    # is not refused by §D4.
    from app.tenants.loans.services import application_service

    with app.app_context():
        with use_tenant(tenant):
            obj = db.session.get(LoanApplication, app_id)
            application_service.submit(obj, actor_id=None)

    # Approve succeeds.
    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            assert db.session.get(LoanApplication, app_id).status == "approved"

    # Reject on an approved application is refused; the state is
    # unchanged (the route flashes and redirects).
    resp = http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={"rejection_code": "other", "rejection_reason": "Too late"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            a = db.session.get(LoanApplication, app_id)
            assert a.status == "approved"
            assert a.rejection_code is None
            assert a.rejection_reason is None


def test_rejected_to_approved_is_refused(app, http_client, tenant):
    """ADR-0036 §D3 — must go back to draft before resubmission."""
    member_id, product_id = _setup(app, tenant)
    http_client.post(
        "/loans/applications/new",
        data=_form_payload(member_id, product_id),
        follow_redirects=False,
    )
    with app.app_context():
        with use_tenant(tenant):
            app_id = LoanApplication.query.first().id

    from app.tenants.loans.services import application_service

    with app.app_context():
        with use_tenant(tenant):
            obj = db.session.get(LoanApplication, app_id)
            application_service.submit(obj, actor_id=None)

    # Reject.
    resp = http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={"rejection_code": "other", "rejection_reason": "Not suitable"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            assert db.session.get(LoanApplication, app_id).status == "rejected"

    # Approve on a rejected application is refused; state unchanged.
    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            assert db.session.get(LoanApplication, app_id).status == "rejected"
