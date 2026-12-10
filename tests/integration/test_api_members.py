"""Integration tests for /api/v1/members (Phase 8.3 commit 6).

Fixture usage mirrors test_api_auth.py: users and members are created
inside an app_context + use_tenant() block, then endpoints are hit via
the Flask test client with a JWT bearer and X-Tenant header.
"""

import uuid
from datetime import date

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.members.models import Member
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


def _create_member(app, tenant, **overrides):
    branch = _branch_id(app, tenant)
    assert branch is not None, "No active Branch in fixture -- seed one"
    data = {
        "first_name": "Alice",
        "last_name": "Testing",
        "phone": "0761234567",
        "date_of_birth": date(1990, 1, 1),
        "gender": "female",
        "branch_id": branch,
        "nin": "CM1234567890ABC",
    }
    data.update(overrides)
    with app.app_context():
        with use_tenant(tenant):
            m = MemberService.create(
                tenant_id=int(tenant["id"]),
                actor_id=None,
                data=data,
            )
            return m.id


def _login(client, tenant, username, password):
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["access_token"]


# ===========================================================================
# Auth + permission gates
# ===========================================================================


def test_list_no_auth_401(app, client, tenant):
    resp = client.get("/api/v1/members")
    assert resp.status_code == 401


def test_list_forbidden_403(app, client, tenant):
    _make_user(app, tenant, "api-member-role", "test-password-1", "member")
    token = _login(client, tenant, "api-member-role", "test-password-1")
    resp = client.get(
        "/api/v1/members",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "forbidden"


# ===========================================================================
# List + PII masking
# ===========================================================================


def test_list_ok_as_teller(app, client, tenant):
    _make_user(app, tenant, "api-teller-list", "test-password-1", "teller")
    _create_member(app, tenant, first_name="Bob", last_name="Listable")
    token = _login(client, tenant, "api-teller-list", "test-password-1")

    resp = client.get(
        "/api/v1/members",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert "items" in body and "pagination" in body
    assert body["pagination"]["page"] == 1
    assert body["pagination"]["per_page"] == 25
    assert body["pagination"]["total"] >= 1
    assert any(it["last_name"] == "Listable" for it in body["items"])


def test_list_masked_pii_for_teller(app, client, tenant):
    _make_user(app, tenant, "api-teller-mask", "test-password-1", "teller")
    mid = _create_member(app, tenant, first_name="Carol", last_name="Masked")
    token = _login(client, tenant, "api-teller-mask", "test-password-1")

    resp = client.get(
        "/api/v1/members",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    row = next(it for it in resp.get_json()["items"] if it["id"] == mid)
    assert row["phone"] != "0761234567"
    assert "X" in row["phone"] or row["phone"] == ""
    assert row["nin"] is None or "X" in row["nin"]


# ===========================================================================
# Detail + PII policy
# ===========================================================================


def test_detail_reveal_pii_with_direct_jwt(app, client, tenant):
    """PII reveal for privileged roles: bypass API login.

    Commit 4 rejects PRIVILEGED_ROLES (tenant_admin, manager, accountant,
    platform_admin) from /auth/login with 422 2fa_required -- browser is
    the only 2FA path. The API PII policy grants reveal to those same
    three tenant roles, so no real caller can log in via the API AND
    receive a reveal token in one flow. Test the endpoint by minting a
    token directly; the endpoint under test is unchanged.

    Gap noted for docs-close: the API cannot reveal PII end-to-end
    today. Either widen PII roles (deviates from docs/08_security.md),
    allow privileged roles through the login path with 2FA completion in
    the API, or accept that PII reveal is a browser-only operation.
    """
    from flask_jwt_extended import create_access_token

    uid = _make_user(app, tenant, "api-manager-pii", "test-password-1", "manager")
    mid = _create_member(app, tenant, first_name="Dave", last_name="Reveal")

    with app.app_context():
        token = create_access_token(
            identity=str(uid),
            additional_claims={
                "tenant_id": int(tenant["id"]),
                "role": "manager",
                "jti": "test-manager-pii-jti",
                "ver": 0,
            },
        )

    resp = client.get(
        f"/api/v1/members/{mid}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    item = resp.get_json()["item"]
    assert item["phone"] == "+256761234567"
    assert item["nin"] == "CM1234567890ABC"


def test_detail_masked_for_teller(app, client, tenant):
    _make_user(app, tenant, "api-teller-detail", "test-password-1", "teller")
    mid = _create_member(app, tenant, first_name="Eve", last_name="Detail")
    token = _login(client, tenant, "api-teller-detail", "test-password-1")

    resp = client.get(
        f"/api/v1/members/{mid}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    item = resp.get_json()["item"]
    assert item["phone"] != "+256761234567"
    assert "X" in item["phone"]


def test_detail_masked_for_auditor(app, client, tenant):
    """Auditor has *.read (so members.read passes) but must NOT see PII.

    Validates the explicit-role PII gate in members.py against
    docs/08_security.md:268-271, bypassing the has_permission wildcard
    over-grant.
    """
    _make_user(app, tenant, "api-auditor-pii", "test-password-1", "auditor")
    mid = _create_member(app, tenant, first_name="Frank", last_name="Audit")
    token = _login(client, tenant, "api-auditor-pii", "test-password-1")

    resp = client.get(
        f"/api/v1/members/{mid}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    item = resp.get_json()["item"]
    assert item["phone"] != "+256761234567"
    assert "X" in item["phone"]


def test_detail_404(app, client, tenant):
    _make_user(app, tenant, "api-teller-404", "test-password-1", "teller")
    token = _login(client, tenant, "api-teller-404", "test-password-1")
    resp = client.get(
        "/api/v1/members/99999999",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


# ===========================================================================
# Create + idempotency
# ===========================================================================


def test_create_ok_with_idempotency_key(app, client, tenant):
    _make_user(app, tenant, "api-lo-create", "test-password-1", "loan_officer")
    branch = _branch_id(app, tenant)
    assert branch is not None
    token = _login(client, tenant, "api-lo-create", "test-password-1")

    resp = client.post(
        "/api/v1/members",
        json={
            "first_name": "Grace",
            "last_name": "New",
            "phone": "0772345678",
            "date_of_birth": "1992-03-04",
            "gender": "female",
            "branch_id": branch,
        },
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": f"create-{uuid.uuid4().hex}",
        },
    )
    assert resp.status_code == 201, resp.get_json()
    item = resp.get_json()["item"]
    assert item["first_name"] == "Grace"
    assert item["status"] == "draft"


def test_create_missing_idempotency_key_400(app, client, tenant):
    _make_user(app, tenant, "api-lo-nokey", "test-password-1", "loan_officer")
    branch = _branch_id(app, tenant)
    token = _login(client, tenant, "api-lo-nokey", "test-password-1")

    resp = client.post(
        "/api/v1/members",
        json={
            "first_name": "Heidi",
            "last_name": "NoKey",
            "phone": "0773345678",
            "date_of_birth": "1993-04-05",
            "gender": "female",
            "branch_id": branch,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "idempotency_key_required"


def test_create_replay_409(app, client, tenant):
    _make_user(app, tenant, "api-lo-replay", "test-password-1", "loan_officer")
    branch = _branch_id(app, tenant)
    token = _login(client, tenant, "api-lo-replay", "test-password-1")

    payload = {
        "first_name": "Ivan",
        "last_name": "Replay",
        "phone": "0774345678",
        "date_of_birth": "1994-05-06",
        "gender": "male",
        "branch_id": branch,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": f"replay-{uuid.uuid4().hex}",
    }
    first = client.post("/api/v1/members", json=payload, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/members", json=payload, headers=headers)
    assert second.status_code == 409
    assert second.get_json()["error"]["code"] == "idempotency_conflict"


# ===========================================================================
# Patch
# ===========================================================================


def test_patch_requires_first_and_last_name(app, client, tenant):
    _make_user(app, tenant, "api-lo-patch1", "test-password-1", "loan_officer")
    mid = _create_member(app, tenant, first_name="Judy", last_name="PatchReq")
    token = _login(client, tenant, "api-lo-patch1", "test-password-1")

    resp = client.patch(
        f"/api/v1/members/{mid}",
        json={"middle_name": "OnlyMiddle"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "missing_name"


def test_patch_ok(app, client, tenant):
    _make_user(app, tenant, "api-lo-patch2", "test-password-1", "loan_officer")
    mid = _create_member(app, tenant, first_name="Ken", last_name="Old")
    token = _login(client, tenant, "api-lo-patch2", "test-password-1")

    resp = client.patch(
        f"/api/v1/members/{mid}",
        json={
            "first_name": "Ken",
            "last_name": "Updated",
            "email": "ken@example.com",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    item = resp.get_json()["item"]
    assert item["last_name"] == "Updated"
    assert item["email"] == "ken@example.com"
