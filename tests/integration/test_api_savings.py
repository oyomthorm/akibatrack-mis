"""Integration tests for /api/v1/savings (Phase 8.3 commit 7)."""

import random
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct
from app.tenants.savings.services import account_service, transaction_service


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


def _setup_account(app, tenant):
    """Create member + product + account. Returns account_id."""
    branch = _branch_id(app, tenant)
    assert branch is not None, "fixture needs an active Branch"
    suffix = f"{random.randint(100000, 999999)}"
    phone = f"07{random.randint(10000000, 99999999)}"

    with app.app_context():
        with use_tenant(tenant):
            member = MemberService.create(
                tenant_id=int(tenant["id"]),
                actor_id=None,
                data={
                    "first_name": "Sav",
                    "last_name": f"Tester{suffix}",
                    "phone": phone,
                    "date_of_birth": date(1990, 1, 1),
                    "gender": "female",
                    "branch_id": branch,
                },
            )

            product = SavingsProduct(
                tenant_id=int(tenant["id"]),
                code=f"SAV{suffix}",
                name=f"Test Savings {suffix}",
                interest_method="flat",
                interest_rate=Decimal("0.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(product)
            db.session.flush()

            account = account_service.open_account(
                member_id=member.id,
                product_id=product.id,
            )
            # account_service.open_account does not commit -- production
            # web relies on Flask request-teardown auto-commit, which does
            # not apply inside a bare app_context. Commit explicitly so
            # the row is visible to the subsequent API request.
            db.session.commit()
            return account.id


def _deposit_direct(app, tenant, account_id, amount_str):
    """Deposit bypassing idempotency (test helper only)."""
    with app.app_context():
        with use_tenant(tenant):
            transaction_service.deposit(
                account_id=account_id,
                amount=Decimal(amount_str),
                actor_id=None,
            )
            # Same rationale as _setup_account: transaction_service does
            # not commit -- the request teardown does in production. Force
            # a commit here so the balance change is visible to the API.
            db.session.commit()


def _set_threshold(app, tenant, value):
    """Set the tenant's maker-checker threshold for this test."""
    from app.platform.tenants.models import TenantConfig

    with app.app_context():
        with use_tenant(tenant):
            tid = int(tenant["id"])
            config = db.session.execute(
                select(TenantConfig).where(TenantConfig.tenant_id == tid)
            ).scalar_one_or_none()
            if config is None:
                config = TenantConfig(tenant_id=tid, settings={})
                db.session.add(config)
                db.session.flush()
            settings = dict(config.settings or {})
            settings["maker_checker_threshold"] = int(value)
            config.settings = settings
            db.session.commit()


def _login(client, tenant, username, password):
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["access_token"]


def _balance(app, tenant, account_id):
    with app.app_context():
        with use_tenant(tenant):
            acct = db.session.get(SavingsAccount, account_id)
            return str(acct.balance)


def _uniq_key():
    return f"test-{random.randint(1, 10**9)}"


# ===========================================================================
# List
# ===========================================================================


def test_accounts_list_401(app, client, tenant):
    resp = client.get("/api/v1/savings/accounts")
    assert resp.status_code == 401


def test_accounts_list_403(app, client, tenant):
    _make_user(app, tenant, "sav-member", "test-password-1", "member")
    token = _login(client, tenant, "sav-member", "test-password-1")
    resp = client.get(
        "/api/v1/savings/accounts",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_accounts_list_ok(app, client, tenant):
    _make_user(app, tenant, "sav-teller", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    token = _login(client, tenant, "sav-teller", "test-password-1")

    resp = client.get(
        "/api/v1/savings/accounts",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert "items" in body and "pagination" in body
    assert body["pagination"]["page"] == 1
    assert any(it["id"] == account_id for it in body["items"])


def test_accounts_list_filter_status(app, client, tenant):
    _make_user(app, tenant, "sav-teller-f", "test-password-1", "teller")
    _setup_account(app, tenant)
    token = _login(client, tenant, "sav-teller-f", "test-password-1")

    resp = client.get(
        "/api/v1/savings/accounts?status=active",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert all(it["status"] == "active" for it in resp.get_json()["items"])


def test_accounts_list_invalid_status(app, client, tenant):
    _make_user(app, tenant, "sav-teller-is", "test-password-1", "teller")
    token = _login(client, tenant, "sav-teller-is", "test-password-1")
    resp = client.get(
        "/api/v1/savings/accounts?status=zzz",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "invalid_status"


# ===========================================================================
# Deposit
# ===========================================================================


def test_deposit_ok(app, client, tenant):
    _make_user(app, tenant, "sav-dep", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    token = _login(client, tenant, "sav-dep", "test-password-1")

    resp = client.post(
        "/api/v1/savings/deposits",
        json={"account_id": account_id, "amount": "1000.00", "notes": "hello"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["kind"] == "deposit"
    assert item["amount"] == "1000.00"
    assert item["balance_after"] == "1000.00"
    assert _balance(app, tenant, account_id) == "1000.00"


def test_deposit_missing_idempotency_key_400(app, client, tenant):
    _make_user(app, tenant, "sav-dep-nokey", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    token = _login(client, tenant, "sav-dep-nokey", "test-password-1")

    resp = client.post(
        "/api/v1/savings/deposits",
        json={"account_id": account_id, "amount": "100.00"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "idempotency_key_required"


def test_deposit_replay_409_balance_unchanged(app, client, tenant):
    """Money-duplication regression: replay must not double-deposit."""
    _make_user(app, tenant, "sav-dep-replay", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    token = _login(client, tenant, "sav-dep-replay", "test-password-1")
    key = _uniq_key()
    body = {"account_id": account_id, "amount": "500.00"}
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": key}

    first = client.post("/api/v1/savings/deposits", json=body, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/savings/deposits", json=body, headers=headers)
    assert second.status_code == 409
    assert second.get_json()["error"]["code"] == "idempotency_conflict"

    assert _balance(app, tenant, account_id) == "500.00"


def test_deposit_negative_amount_422(app, client, tenant):
    _make_user(app, tenant, "sav-dep-neg", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    token = _login(client, tenant, "sav-dep-neg", "test-password-1")

    resp = client.post(
        "/api/v1/savings/deposits",
        json={"account_id": account_id, "amount": "-10.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "invalid_amount"


def test_deposit_404(app, client, tenant):
    _make_user(app, tenant, "sav-dep-404", "test-password-1", "teller")
    token = _login(client, tenant, "sav-dep-404", "test-password-1")

    resp = client.post(
        "/api/v1/savings/deposits",
        json={"account_id": 99999999, "amount": "100.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 404


# ===========================================================================
# Withdrawal
# ===========================================================================


def test_withdrawal_below_threshold_ok(app, client, tenant):
    _set_threshold(app, tenant, 10_000_000)
    _make_user(app, tenant, "sav-wd-below", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    _deposit_direct(app, tenant, account_id, "100000.00")
    token = _login(client, tenant, "sav-wd-below", "test-password-1")

    resp = client.post(
        "/api/v1/savings/withdrawals",
        json={"account_id": account_id, "amount": "100.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["kind"] == "withdrawal"
    assert item["approved_by_user_id"] is None


def test_withdrawal_above_threshold_no_approver_422(app, client, tenant):
    _set_threshold(app, tenant, 100)
    _make_user(app, tenant, "sav-wd-noapp", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    _deposit_direct(app, tenant, account_id, "10000.00")
    token = _login(client, tenant, "sav-wd-noapp", "test-password-1")

    resp = client.post(
        "/api/v1/savings/withdrawals",
        json={"account_id": account_id, "amount": "200.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "approval_required"


def test_withdrawal_above_threshold_with_approver_ok(app, client, tenant):
    """Manager (privileged, cannot log in via API) supplies creds as approver.

    The maker is a teller (logs in via API); the approver is a manager whose
    username + password travel in the request body. maker_checker_service
    verifies them, checks self-approval, and checks savings.approve without
    issuing a second token.
    """
    _set_threshold(app, tenant, 100)
    _make_user(app, tenant, "sav-wd-maker", "test-password-1", "teller")
    _make_user(app, tenant, "sav-wd-approver", "test-password-1", "manager")
    account_id = _setup_account(app, tenant)
    _deposit_direct(app, tenant, account_id, "10000.00")
    token = _login(client, tenant, "sav-wd-maker", "test-password-1")

    resp = client.post(
        "/api/v1/savings/withdrawals",
        json={
            "account_id": account_id,
            "amount": "200.00",
            "approver_username": "sav-wd-approver",
            "approver_password": "test-password-1",
            "approval_reason": "test above-threshold",
        },
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["kind"] == "withdrawal"
    assert item["approved_by_user_id"] is not None
    assert item["approval_reason"] == "test above-threshold"


def test_withdrawal_self_approval_422(app, client, tenant):
    _set_threshold(app, tenant, 100)
    _make_user(app, tenant, "sav-wd-self", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    _deposit_direct(app, tenant, account_id, "10000.00")
    token = _login(client, tenant, "sav-wd-self", "test-password-1")

    # Maker and approver are the same user.
    resp = client.post(
        "/api/v1/savings/withdrawals",
        json={
            "account_id": account_id,
            "amount": "200.00",
            "approver_username": "sav-wd-self",
            "approver_password": "test-password-1",
        },
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "self_approval_refused"


def test_withdrawal_insufficient_balance_422(app, client, tenant):
    _set_threshold(app, tenant, 10_000_000)
    _make_user(app, tenant, "sav-wd-insuf", "test-password-1", "teller")
    account_id = _setup_account(app, tenant)
    _deposit_direct(app, tenant, account_id, "100.00")
    token = _login(client, tenant, "sav-wd-insuf", "test-password-1")

    resp = client.post(
        "/api/v1/savings/withdrawals",
        json={"account_id": account_id, "amount": "200.00"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "insufficient_funds"
