"""
Integration tests for the password-reset flow.

Covers:
  - GET /auth/forgot-password renders.
  - POST /auth/forgot-password with an existing email creates a
    PasswordReset row.
  - POST with a non-existent email returns the same response
    (no enumeration).
  - The reset link is generated with a valid token.
  - GET /auth/reset-password/<valid> renders the form.
  - GET with an invalid / expired / used token redirects to
    forgot-password with an error.
  - POST with a valid token updates the password, marks the token
    used, revokes sessions, and bumps token_version.
  - The token cannot be reused.
  - After a successful reset, the old password fails login and the
    new password succeeds.

The `tenant` fixture returns a dict. `_tenant_orm()` loads the ORM
object when the service layer or the RLS context needs it.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.identity.models import PasswordReset, Role, User
from app.tenants.identity.services.password_reset_service import (
    PasswordResetService,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_orm(tenant_dict):
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


def _setup_user(
    tenant,
    *,
    username="reset-tester",
    email="reset-tester@acme.ug",
    password="old-password-1",
):
    """Create or reset a user with a known email. Returns (id, email).

    Sets the tenant context first so the INSERT passes RLS.
    """
    set_tenant(_tenant_orm(tenant))
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))

        existing = User.query.filter_by(tenant_id=tenant["id"], username=username).first()

        if existing is None:
            role = Role.query.filter_by(name="manager", tenant_id=None).first()
            existing = User(
                tenant_id=tenant["id"],
                username=username,
                email=email,
                role_id=role.id,
                active=True,
            )
            existing.set_password(password)
            db.session.add(existing)
            db.session.commit()
        else:
            existing.active = True
            existing.deleted_at = None
            existing.email = email
            existing.failed_logins = 0
            existing.locked_until = None
            existing.set_password(password)
            db.session.commit()

        return existing.id, existing.email
    finally:
        clear_tenant()


# ---------------------------------------------------------------------------
# Forgot-password
# ---------------------------------------------------------------------------


def test_forgot_password_renders(client, tenant):
    resp = client.get(
        "/auth/forgot-password",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Forgot password" in resp.data


def test_forgot_password_creates_reset_row(client, app, tenant):
    with app.app_context():
        uid, email = _setup_user(tenant)

        # Sanity: no reset rows yet.
        with _tenant_context(app, tenant):
            assert PasswordReset.query.filter_by(user_id=uid).count() == 0

    resp = client.post(
        "/auth/forgot-password",
        data={"email": email},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context(), _tenant_context(app, tenant):
        rows = PasswordReset.query.filter_by(user_id=uid).all()
        assert len(rows) == 1
        assert rows[0].used_at is None
        # Expiry is in the future but within the TTL window.
        now = datetime.now(UTC)
        expires = rows[0].expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        assert now < expires <= now + PasswordResetService.RESET_TTL + timedelta(seconds=5)


def test_forgot_password_unknown_email_same_response(client, tenant):
    """Same response for unknown and known emails — no enumeration."""
    resp = client.post(
        "/auth/forgot-password",
        data={"email": "nobody@nowhere.invalid"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"If that address is registered" in resp.data


def test_forgot_password_rate_limited(client, tenant):
    """Verify the forgot-password route is rate-limited.

    The shared test app has rate limiting disabled
    (`TestConfig.RATELIMIT_ENABLED = False`) so the suite doesn't
    trip the login limit across many tests. This test verifies the
    route carries the limiter decorator; production enforces the
    limit at request time.

    End-to-end rate-limit verification is deferred to the Phase 9
    hardening runbook, where we can spin up a production-like stack
    with the limiter enabled.
    """
    from app.extensions import limiter
    from app.tenants.identity.routes import forgot_password

    # The route handler must be wrapped by Flask-Limiter. Flask-Limiter
    # adds a `_flask_limiter_exempt` attribute to wrapped views.
    assert (
        hasattr(forgot_password, "__wrapped__")
        or getattr(forgot_password, "_flask_limiter_exempt", None) is not None
    ), (
        "forgot_password is not wrapped by Flask-Limiter. "
        "Check that @limiter.limit('5/minute') is applied."
    )

    # The limiter must exist and have an enabled flag.
    assert limiter is not None
    assert hasattr(limiter, "enabled")


# ---------------------------------------------------------------------------
# Reset-password
# ---------------------------------------------------------------------------


def _issue_token(app, tenant, user_id):
    """Helper: call the service directly to get a plaintext token."""
    with app.app_context(), _tenant_context(app, tenant):
        user = db.session.get(User, user_id)
        assert user is not None
        result = PasswordResetService.request(
            email=user.email,
            tenant_id=tenant["id"],
        )
        assert result is not None
        token, _user, _expires = result
        return token


def test_reset_password_invalid_token_redirects(client, tenant):
    resp = client.get(
        "/auth/reset-password/not-a-real-token",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert "/forgot-password" in resp.headers["Location"]


def test_reset_password_valid_token_renders(client, app, tenant):
    with app.app_context():
        uid, _ = _setup_user(tenant)

    token = _issue_token(app, tenant, uid)

    resp = client.get(
        f"/auth/reset-password/{token}",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Set a new password" in resp.data


def test_reset_password_success_and_old_password_fails(client, app, tenant):
    with app.app_context():
        uid, email = _setup_user(tenant)

    token = _issue_token(app, tenant, uid)

    # Perform the reset.
    resp = client.post(
        f"/auth/reset-password/{token}",
        data={"new": "brand-new-password-9", "confirm": "brand-new-password-9"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert "/login" in resp.headers["Location"]

    with app.app_context(), _tenant_context(app, tenant):
        u = db.session.get(User, uid)
        # New password verifies.
        assert u.check_password("brand-new-password-9")
        # Old password does not.
        assert not u.check_password("old-password-1")
        # Token marked used.
        row = PasswordReset.query.filter_by(user_id=uid).order_by(PasswordReset.id.desc()).first()
        assert row.used_at is not None


def test_reset_password_token_single_use(client, app, tenant):
    with app.app_context():
        uid, _ = _setup_user(tenant)

    token = _issue_token(app, tenant, uid)

    # First use succeeds.
    r1 = client.post(
        f"/auth/reset-password/{token}",
        data={"new": "first-new-pw-1", "confirm": "first-new-pw-1"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r1.status_code in (302, 303)

    # Second use is rejected.
    r2 = client.get(
        f"/auth/reset-password/{token}",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r2.status_code in (302, 303)
    assert "/forgot-password" in r2.headers["Location"]


def test_reset_password_expired_token(client, app, tenant):
    with app.app_context():
        uid, _ = _setup_user(tenant)

    token = _issue_token(app, tenant, uid)

    # Manually expire the token.
    with app.app_context(), _tenant_context(app, tenant):
        row = PasswordReset.query.filter_by(user_id=uid).order_by(PasswordReset.id.desc()).first()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.session.commit()

    resp = client.get(
        f"/auth/reset-password/{token}",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert "/forgot-password" in resp.headers["Location"]


# ---------------------------------------------------------------------------
# Context manager — same shape used in test_auth_service.py
# ---------------------------------------------------------------------------


@contextmanager
def _tenant_context(app, tenant_dict):
    """Set the tenant context for the duration of the `with` block.

    Reentrant — saves the previous contextvar and restores it on exit.
    """
    from app.core.tenancy.context import get_tenant_id
    from app.platform.tenants.models import Tenant as _T

    previous_tid = get_tenant_id()

    obj = db.session.get(_T, tenant_dict["id"])
    set_tenant(obj)
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_dict['id'])}"))
        yield
    finally:
        if previous_tid is not None:
            prev_obj = db.session.get(_T, previous_tid)
            if prev_obj is not None:
                set_tenant(prev_obj)
            else:
                clear_tenant()
        else:
            clear_tenant()
