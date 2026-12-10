"""Integration tests for /api/v1/auth/* (Phase 8.3, ADR-0050).

Mirrors the user-creation pattern in test_audit_viewer.py: create users
inside a use_tenant context (fixtures run outside app_context), then hit
the endpoint through the Flask test client with an X-Tenant header.

JWT-raised 401s are NOT enveloped by api_error -- flask_jwt_extended
registers its own error handlers for NoAuthorizationError. That is a
commit-8 spec concern; these tests assert status only where the JWT
handler (not the view) produces the response.
"""

from flask_jwt_extended import decode_token

from app.conftest import use_tenant
from app.extensions import db
from app.redis_client import redis_client
from app.tenants.identity.models import Role, User


def _make_user(app, tenant, username, password, role_name):
    """Create-or-update a user inside the tenant context.

    Idempotent: matches test_audit_viewer._get_or_create so re-running the
    file does not collide on ux_user_tenant_username.
    """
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


def test_login_ok(app, client, tenant):
    _make_user(app, tenant, "api-teller", "test-password-1", "teller")
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "api-teller", "password": "test-password-1"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["expires_in"] == 900
    assert body["user"]["role"] == "teller"
    assert body["user"]["tenant_id"] == int(tenant["id"])

    with app.app_context():
        claims = decode_token(body["access_token"])
    assert claims["tenant_id"] == int(tenant["id"])
    assert claims["role"] == "teller"
    assert claims["ver"] == 0
    assert claims["jti"]

    # issue_tokens wrote the rt:{jti} marker (regression test for the
    # timedelta(...).seconds == 0 bug).
    assert redis_client.raw().exists(f"rt:{claims['jti']}") == 1


def test_login_bad_password(app, client, tenant):
    _make_user(app, tenant, "api-bad", "test-password-1", "teller")
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "api-bad", "password": "wrong"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 401
    err = resp.get_json()["error"]
    assert err["code"] == "invalid_credentials"


def test_login_privileged_2fa_required(app, client, tenant):
    _make_user(app, tenant, "api-admin", "test-password-1", "tenant_admin")
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "api-admin", "password": "test-password-1"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 422
    body = resp.get_json()
    assert body["error"]["code"] == "2fa_required"
    assert "access_token" not in body


def test_refresh_rotates(app, client, tenant):
    _make_user(app, tenant, "api-rotate", "test-password-1", "teller")
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "api-rotate", "password": "test-password-1"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert login.status_code == 200, login.get_json()
    old_refresh = login.get_json()["refresh_token"]

    # Rotate.
    resp = client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {old_refresh}"},
    )
    assert resp.status_code == 200, resp.get_json()
    new_refresh = resp.get_json()["refresh_token"]
    assert new_refresh != old_refresh

    # Old refresh must now be rejected.
    resp2 = client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {old_refresh}"},
    )
    assert resp2.status_code == 401
    assert resp2.get_json()["error"]["code"] == "token_revoked"

    with app.app_context():
        old_jti = decode_token(old_refresh)["jti"]
    assert redis_client.raw().exists(f"revoked:{old_jti}") == 1
    assert redis_client.raw().exists(f"rt:{old_jti}") == 0

    # New refresh works.
    resp3 = client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {new_refresh}"},
    )
    assert resp3.status_code == 200


def test_logout_revokes(app, client, tenant):
    _make_user(app, tenant, "api-logout", "test-password-1", "teller")
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "api-logout", "password": "test-password-1"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert login.status_code == 200
    access = login.get_json()["access_token"]
    refresh = login.get_json()["refresh_token"]

    resp = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 204

    # Paired refresh must now be rejected.
    resp2 = client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {refresh}"},
    )
    assert resp2.status_code == 401
    assert resp2.get_json()["error"]["code"] == "token_revoked"

    with app.app_context():
        jti = decode_token(access)["jti"]
    assert redis_client.raw().exists(f"revoked:{jti}") == 1
    assert redis_client.raw().exists(f"rt:{jti}") == 0


def test_logout_unauthenticated_returns_401_not_404(client):
    """Logout must be in public-set: no token + no tenant -> 401, not 404.

    HTTP_HOST override forces the resolver past the loopback dev rescue,
    so g.tenant is None and only the public-set entry keeps this from
    aborting 404. The 401 body is produced by flask_jwt_extended's own
    handler (not api_error), so assert status only.
    """
    resp = client.post(
        "/api/v1/auth/logout",
        environ_overrides={"HTTP_HOST": "unknown.example.com"},
    )
    assert resp.status_code == 401, (
        f"expected 401 (public-set + jwt_required); got "
        f"{resp.status_code}: {resp.get_data(as_text=True)[:200]}"
    )


def test_logout_revokes_access_token(app, client, tenant):
    """Regression for ADR-0050 R9.3.

    Writer (tokens.py:revoke_jti) uses redis_client.raw().setex() --
    global key `revoked:<jti>`. Reader (app/__init__.py:178) used
    redis_client.get() -- namespaced key `t:<tid>:revoked:<jti>`. The
    mismatch let revoked access tokens pass @jwt_required() with 200.

    Symptom: second logout with a revoked access token returned 204
    before the fix (view re-runs, deletes nonexistent rt:{jti}, re-sets
    revoked:{jti}). After the fix the blocklist loader fires on the
    second call and returns 401.
    """
    _make_user(app, tenant, "api-revoke", "test-password-1", "teller")
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "api-revoke", "password": "test-password-1"},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert login.status_code == 200
    access = login.get_json()["access_token"]

    first = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert first.status_code == 204

    second = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert second.status_code == 401, (
        f"revoked access token accepted: {second.status_code} "
        f"{second.get_data(as_text=True)[:200]}"
    )
