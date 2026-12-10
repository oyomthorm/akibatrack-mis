"""Integration tests for /api/v1/shares (Phase 8.3 commit 8)."""

import random
from datetime import date
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.shares.models import ShareAccount, ShareProduct
from app.tenants.shares.services import account_service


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


def _setup_share_account(app, tenant, *, par_value="10.00"):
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
                    "first_name": "Shr",
                    "last_name": f"Tester{suffix}",
                    "phone": phone,
                    "date_of_birth": date(1990, 1, 1),
                    "gender": "female",
                    "branch_id": branch,
                },
            )
            product = ShareProduct(
                tenant_id=int(tenant["id"]),
                code=f"SHR{suffix}",
                name=f"Test Share {suffix}",
                par_value=Decimal(par_value),
                minimum_shares=0,
                active=True,
            )
            db.session.add(product)
            db.session.flush()
            account = account_service.get_or_create_account(
                member_id=member.id,
                product_id=product.id,
            )
            # get_or_create_account uses flush, not commit -- production
            # relies on Flask request teardown. In a bare app_context the
            # teardown never runs, so commit explicitly here.
            db.session.commit()
            return account.id


def _deactivate_product_for(app, tenant, account_id):
    """Flip the account's product to inactive (for purchase_422 test)."""
    with app.app_context():
        with use_tenant(tenant):
            acct = db.session.get(ShareAccount, account_id)
            prod = db.session.get(ShareProduct, acct.product_id)
            prod.active = False
            db.session.commit()


def _shares_held(app, tenant, account_id):
    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(ShareAccount, account_id).shares_held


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


def test_accounts_list_401(app, client, tenant):
    resp = client.get("/api/v1/shares/accounts")
    assert resp.status_code == 401


def test_accounts_list_403(app, client, tenant):
    _make_user(app, tenant, "shr-member", "test-password-1", "member")
    token = _login(client, tenant, "shr-member", "test-password-1")
    resp = client.get(
        "/api/v1/shares/accounts",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_accounts_list_ok(app, client, tenant):
    _make_user(app, tenant, "shr-teller", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    token = _login(client, tenant, "shr-teller", "test-password-1")

    resp = client.get(
        "/api/v1/shares/accounts",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert "items" in body and "pagination" in body
    assert body["pagination"]["page"] == 1
    assert any(it["id"] == account_id for it in body["items"])


def test_accounts_list_filter_member(app, client, tenant):
    _make_user(app, tenant, "shr-teller-f", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            member_id = db.session.get(ShareAccount, account_id).member_id
    token = _login(client, tenant, "shr-teller-f", "test-password-1")

    resp = client.get(
        f"/api/v1/shares/accounts?member_id={member_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    items = resp.get_json()["items"]
    assert all(it["member_id"] == member_id for it in items)
    assert any(it["id"] == account_id for it in items)


# ===========================================================================
# Purchase
# ===========================================================================


def test_purchase_ok(app, client, tenant):
    _make_user(app, tenant, "shr-buy", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant, par_value="10.00")
    token = _login(client, tenant, "shr-buy", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": account_id, "shares": 5, "notes": "hello"},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["kind"] == "purchase"
    assert item["shares"] == 5
    assert item["amount"] == "50.00"
    assert _shares_held(app, tenant, account_id) == 5


def test_purchase_missing_idempotency_key_400(app, client, tenant):
    _make_user(app, tenant, "shr-buy-nokey", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    token = _login(client, tenant, "shr-buy-nokey", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": account_id, "shares": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "idempotency_key_required"


def test_purchase_replay_409_shares_unchanged(app, client, tenant):
    """Share-duplication regression: replay must not double-purchase."""
    _make_user(app, tenant, "shr-buy-replay", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant, par_value="10.00")
    token = _login(client, tenant, "shr-buy-replay", "test-password-1")
    key = _uniq_key()
    body = {"account_id": account_id, "shares": 3}
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": key}

    first = client.post("/api/v1/shares/purchases", json=body, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/shares/purchases", json=body, headers=headers)
    assert second.status_code == 409
    assert second.get_json()["error"]["code"] == "idempotency_conflict"

    assert _shares_held(app, tenant, account_id) == 3


def test_purchase_zero_shares_422(app, client, tenant):
    _make_user(app, tenant, "shr-buy-zero", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    token = _login(client, tenant, "shr-buy-zero", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": account_id, "shares": 0},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "invalid_shares"


def test_purchase_missing_shares_422(app, client, tenant):
    _make_user(app, tenant, "shr-buy-nosh", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    token = _login(client, tenant, "shr-buy-nosh", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": account_id},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "missing_shares"


def test_purchase_404(app, client, tenant):
    _make_user(app, tenant, "shr-buy-404", "test-password-1", "teller")
    token = _login(client, tenant, "shr-buy-404", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": 99999999, "shares": 1},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 404


def test_purchase_product_inactive_422(app, client, tenant):
    _make_user(app, tenant, "shr-buy-inact", "test-password-1", "teller")
    account_id = _setup_share_account(app, tenant)
    _deactivate_product_for(app, tenant, account_id)
    token = _login(client, tenant, "shr-buy-inact", "test-password-1")

    resp = client.post(
        "/api/v1/shares/purchases",
        json={"account_id": account_id, "shares": 1},
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": _uniq_key(),
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "product_inactive"
