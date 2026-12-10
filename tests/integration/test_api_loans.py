"""Integration tests for /api/v1/loans (Phase 8.3 commit 11)."""

import random
from datetime import date
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.loans.models import Loan, LoanApplication, LoanProduct
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch


def _make_user(app, tenant, username, password, role_name):
    with app.app_context():
        with use_tenant(tenant):
            role = Role.query.filter_by(name=role_name, tenant_id=None).first()
            assert role is not None, f"Role {role_name!r} not seeded"
            u = User.query.filter_by(tenant_id=int(tenant["id"]), username=username).first()
            if u is None:
                u = User(
                    tenant_id=int(tenant["id"]),
                    username=username,
                    email=f"{username}@test.ug",
                    role_id=role.id,
                    active=True,
                )
                u.set_password(password)
                db.session.add(u)
            else:
                u.active = True
                u.deleted_at = None
                u.failed_logins = 0
                u.locked_until = None
                u.role_id = role.id
                u.set_password(password)
            db.session.commit()
            return u.id


def _branch_id(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            b = Branch.query.filter(Branch.active.is_(True)).first()
            return b.id if b else None


def _setup_member_and_product(app, tenant):
    """Return (member_id, product_id)."""
    branch = _branch_id(app, tenant)
    assert branch is not None, "fixture needs active Branch"
    suffix = f"{random.randint(100000, 999999)}"
    phone = f"07{random.randint(10000000, 99999999)}"

    with app.app_context():
        with use_tenant(tenant):
            member = MemberService.create(
                tenant_id=int(tenant["id"]),
                actor_id=None,
                data={
                    "first_name": "Lon",
                    "last_name": f"Tester{suffix}",
                    "phone": phone,
                    "date_of_birth": date(1990, 1, 1),
                    "gender": "female",
                    "branch_id": branch,
                    # MemberService.create defaults to status="draft";
                    # application_service._assert_member_active requires
                    # "active" (L471-475).
                    "status": "active",
                },
            )
            product = LoanProduct(
                tenant_id=int(tenant["id"]),
                code=f"LN{suffix}",
                name=f"Test Loan {suffix}",
                interest_method="flat",
                interest_rate=Decimal("10.000000"),
                min_amount=Decimal("100.00"),
                max_amount=Decimal("1000000.00"),
                min_term_months=1,
                max_term_months=60,
                # Disables the savings-multiple check at
                # application_service._assert_savings_multiple L534-536:
                # "multiple <= 0 -> return". Test members have no savings
                # accounts; setting the multiple to 0 lets the loan
                # application go through without a savings setup.
                max_savings_multiple=Decimal("0.00"),
                active=True,
            )
            db.session.add(product)
            db.session.commit()
            return member.id, product.id


def _create_application_via_service(app, tenant, member_id, product_id):
    """Create a draft application. Returns application_id."""
    from app.tenants.loans.services import application_service

    with app.app_context():
        with use_tenant(tenant):
            a = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("10000.00"),
                requested_term_months=12,
                purpose="test",
            )
            return a.id


def _seed_disbursed_loan(app, tenant, member_id, product_id, application_id):
    """Seed a Loan row directly. Returns loan_id.

    Skips the state machine (submit → review → approve → disburse) because
    disbursement_service.py is 0 bytes in Phase 8.3. The model permits
    direct construction; repayment_service operates on the resulting
    row as if it had gone through disbursement. This mirrors the
    savings test's _deposit_direct helper: bypass the API to set up
    state that the API test then reads.
    """
    with app.app_context():
        with use_tenant(tenant):
            loan = Loan(
                tenant_id=int(tenant["id"]),
                member_id=member_id,
                product_id=product_id,
                application_id=application_id,
                principal=Decimal("10000.00"),
                interest_rate=Decimal("10.000000"),
                interest_method="flat",
                term_months=12,
                schedule_frequency="monthly",
                status="active",
                balance_principal=Decimal("10000.00"),
                balance_interest=Decimal("0.00"),
                balance_penalty=Decimal("0.00"),
                balance_credit=Decimal("0.00"),
            )
            db.session.add(loan)
            db.session.commit()
            return loan.id


def _login(client, tenant, username, password):
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["access_token"]


def _uniq_key():
    return f"test-{random.randint(1, 10**9)}"


# ===========================================================================
# List
# ===========================================================================


def test_loans_list_401(app, client, tenant):
    resp = client.get("/api/v1/loans")
    assert resp.status_code == 401


def test_loans_list_403(app, client, tenant):
    _make_user(app, tenant, "lon-member", "test-password-1", "member")
    token = _login(client, tenant, "lon-member", "test-password-1")
    resp = client.get(
        "/api/v1/loans",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_loans_list_ok(app, client, tenant):
    _make_user(app, tenant, "lon-officer", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    app_id = _create_application_via_service(app, tenant, member_id, product_id)
    token = _login(client, tenant, "lon-officer", "test-password-1")

    resp = client.get(
        "/api/v1/loans",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert "items" in body and "pagination" in body
    assert any(it["id"] == app_id for it in body["items"])


def test_loans_list_filter_status(app, client, tenant):
    _make_user(app, tenant, "lon-officer-f", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    _create_application_via_service(app, tenant, member_id, product_id)
    token = _login(client, tenant, "lon-officer-f", "test-password-1")

    resp = client.get(
        "/api/v1/loans?status=draft",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert all(it["status"] == "draft" for it in resp.get_json()["items"])


# ===========================================================================
# Create
# ===========================================================================


def test_create_application_ok(app, client, tenant):
    _make_user(app, tenant, "lon-create", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    token = _login(client, tenant, "lon-create", "test-password-1")

    resp = client.post(
        "/api/v1/loans",
        json={
            "member_id": member_id,
            "product_id": product_id,
            "requested_amount": "5000.00",
            "requested_term_months": 6,
            "purpose": "school fees",
        },
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["status"] == "draft"
    assert item["requested_amount"] == "5000.00"
    assert item["requested_term_months"] == 6


def test_create_missing_idempotency_key_400(app, client, tenant):
    _make_user(app, tenant, "lon-nokey", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    token = _login(client, tenant, "lon-nokey", "test-password-1")

    resp = client.post(
        "/api/v1/loans",
        json={
            "member_id": member_id,
            "product_id": product_id,
            "requested_amount": "1000.00",
            "requested_term_months": 3,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "idempotency_key_required"


def test_create_replay_409(app, client, tenant):
    _make_user(app, tenant, "lon-replay", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    token = _login(client, tenant, "lon-replay", "test-password-1")
    key = _uniq_key()
    body = {
        "member_id": member_id,
        "product_id": product_id,
        "requested_amount": "2000.00",
        "requested_term_months": 6,
    }
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": key}

    first = client.post("/api/v1/loans", json=body, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/loans", json=body, headers=headers)
    assert second.status_code == 409


def test_create_missing_field_422(app, client, tenant):
    _make_user(app, tenant, "lon-miss", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    token = _login(client, tenant, "lon-miss", "test-password-1")

    resp = client.post(
        "/api/v1/loans",
        json={"member_id": member_id, "product_id": product_id},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "missing_requested_term_months"


# ===========================================================================
# Detail
# ===========================================================================


def test_get_application_ok(app, client, tenant):
    _make_user(app, tenant, "lon-get", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    app_id = _create_application_via_service(app, tenant, member_id, product_id)
    token = _login(client, tenant, "lon-get", "test-password-1")

    resp = client.get(
        f"/api/v1/loans/{app_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    item = resp.get_json()["item"]
    assert item["id"] == app_id
    assert item["status"] == "draft"


def test_get_application_404(app, client, tenant):
    _make_user(app, tenant, "lon-404", "test-password-1", "loan_officer")
    token = _login(client, tenant, "lon-404", "test-password-1")
    resp = client.get(
        "/api/v1/loans/99999999",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


# ===========================================================================
# Repayment
# ===========================================================================


def test_repayment_no_loan_404(app, client, tenant):
    """Application exists but no disbursed Loan -> 404 no_disbursed_loan."""
    _make_user(app, tenant, "lon-repay-noloan", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    app_id = _create_application_via_service(app, tenant, member_id, product_id)
    token = _login(client, tenant, "lon-repay-noloan", "test-password-1")

    resp = client.post(
        f"/api/v1/loans/{app_id}/repayments",
        json={"amount": "100.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 404
    assert resp.get_json()["error"]["code"] == "no_disbursed_loan"


def test_repayment_missing_key_400(app, client, tenant):
    _make_user(app, tenant, "lon-repay-nokey", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    app_id = _create_application_via_service(app, tenant, member_id, product_id)
    _seed_disbursed_loan(app, tenant, member_id, product_id, app_id)
    token = _login(client, tenant, "lon-repay-nokey", "test-password-1")

    resp = client.post(
        f"/api/v1/loans/{app_id}/repayments",
        json={"amount": "100.00"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "idempotency_key_required"


def test_repayment_happy(app, client, tenant):
    _make_user(app, tenant, "lon-repay-ok", "test-password-1", "loan_officer")
    member_id, product_id = _setup_member_and_product(app, tenant)
    app_id = _create_application_via_service(app, tenant, member_id, product_id)
    _seed_disbursed_loan(app, tenant, member_id, product_id, app_id)
    token = _login(client, tenant, "lon-repay-ok", "test-password-1")

    resp = client.post(
        f"/api/v1/loans/{app_id}/repayments",
        json={"amount": "1000.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    # 1000 against 10000 principal (no interest, no penalty) -> balance drops
    assert Decimal(item["balance_principal"]) == Decimal("9000.00")
