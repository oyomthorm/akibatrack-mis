"""
Integration tests for 2FA enrolment.

The 2FA enforcement (privileged roles must enrol before login) is
controlled by `ENFORCE_2FA_FOR_PRIVILEGED`, which is False in
TestConfig so the rest of the suite doesn't have to set up 2FA for
every privileged user. This file turns it on per-test via the
`enforce_2fa` fixture.
"""

import re

import pyotp
import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.identity.models import RecoveryCode, Role, User
from app.tenants.identity.services.recovery_code_service import (
    RecoveryCodeService,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def enforce_2fa(app):
    """Turn on 2FA enforcement for the duration of the test."""
    prev = app.config.get("ENFORCE_2FA_FOR_PRIVILEGED", False)
    app.config["ENFORCE_2FA_FOR_PRIVILEGED"] = True
    try:
        yield
    finally:
        app.config["ENFORCE_2FA_FOR_PRIVILEGED"] = prev


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_orm(tenant_dict):
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


def _tenant_ctx(app, tenant):
    from contextlib import contextmanager

    @contextmanager
    def _ctx():
        set_tenant(_tenant_orm(tenant))
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            yield
        finally:
            clear_tenant()

    return _ctx()


def _make_user(app, tenant, *, username, role_name, password="test-password-1", totp_secret=None):
    """Create or reset a user with a role. Returns (id, username)."""
    with app.app_context(), _tenant_ctx(app, tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
                totp_secret=totp_secret,
            )
            u.set_password(password)
            db.session.add(u)
            db.session.commit()
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.totp_secret = totp_secret
            u.set_password(password)
            db.session.commit()
        return u.id, u.username


def _login_password_only(client, slug, username, password="test-password-1"):
    """POST /auth/login. Returns the response (a 302 on success)."""
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )


def _assert_login_redirects_to(response, fragment: str) -> None:
    assert response.status_code in (302, 303), (
        f"login did not redirect: got {response.status_code}, " f"body={response.data[:200]!r}"
    )
    assert fragment in response.headers.get("Location", ""), (
        f"expected redirect to contain {fragment!r}, " f"got {response.headers.get('Location')!r}"
    )


def _extract_secret_from_page(html_bytes: bytes) -> str:
    """Extract the TOTP secret from the enroll page."""
    m = re.search(rb"<code>([A-Z2-9]{16,64})</code>", html_bytes)
    assert m, (
        "could not extract the TOTP secret from the enroll page. "
        f"page length: {len(html_bytes)} bytes. "
        f"first 500 bytes: {html_bytes[:500]!r}"
    )
    return m.group(1).decode()


def _enroll_full(app, client, tenant, *, username, password="test-password-1"):
    """Create a privileged user, log in, enroll, return
    (uid, secret, recovery_codes). Requires `enforce_2fa` active.
    """
    uid, _ = _make_user(
        app,
        tenant,
        username=username,
        role_name="tenant_admin",
        password=password,
    )

    r = _login_password_only(client, tenant["slug"], username, password)
    _assert_login_redirects_to(r, "/auth/2fa/required")

    r = client.get(
        "/auth/2fa/enroll",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert r.status_code == 200, f"/auth/2fa/enroll GET failed: {r.status_code} {r.data[:200]!r}"

    secret = _extract_secret_from_page(r.data)

    code = pyotp.TOTP(secret).now()
    r = client.post(
        "/auth/2fa/enroll",
        data={"code": code},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303), f"enroll POST failed: {r.status_code} {r.data[:200]!r}"
    assert "/auth/2fa/recovery-codes" in r.headers.get(
        "Location", ""
    ), f"unexpected redirect: {r.headers.get('Location')!r}"

    r = client.get(
        "/auth/2fa/recovery-codes",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert r.status_code == 200, "recovery codes page did not render"
    codes = re.findall(rb"([A-Z2-9]{5}-[A-Z2-9]{5})", r.data)
    assert codes, "no recovery codes found in the response"
    return uid, secret, [c.decode() for c in codes]


# ---------------------------------------------------------------------------
# Enforcement
# ---------------------------------------------------------------------------


def test_privileged_user_without_secret_is_forced_to_enroll(app, client, tenant, enforce_2fa):
    _make_user(app, tenant, username="boss", role_name="tenant_admin")

    resp = _login_password_only(client, tenant["slug"], "boss")
    _assert_login_redirects_to(resp, "/auth/2fa/required")


def test_non_privileged_user_skips_2fa(app, client, tenant, enforce_2fa):
    _make_user(app, tenant, username="teller1", role_name="teller")

    resp = _login_password_only(client, tenant["slug"], "teller1")
    assert resp.status_code in (302, 303)
    assert "/auth/2fa" not in resp.headers.get("Location", "")


def test_required_page_renders(app, client, tenant, enforce_2fa):
    _make_user(app, tenant, username="boss2", role_name="tenant_admin")
    r = _login_password_only(client, tenant["slug"], "boss2")
    _assert_login_redirects_to(r, "/auth/2fa/required")

    resp = client.get(
        "/auth/2fa/required",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Enrol now" in resp.data


# ---------------------------------------------------------------------------
# Enrolment
# ---------------------------------------------------------------------------


def test_enroll_get_renders_qr(app, client, tenant, enforce_2fa):
    _make_user(app, tenant, username="boss3", role_name="tenant_admin")
    r = _login_password_only(client, tenant["slug"], "boss3")
    _assert_login_redirects_to(r, "/auth/2fa/required")

    resp = client.get(
        "/auth/2fa/enroll",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"data:image/png;base64" in resp.data
    secret = _extract_secret_from_page(resp.data)
    assert 16 <= len(secret) <= 64


def test_enroll_post_with_valid_code(app, client, tenant, enforce_2fa):
    uid, secret, _ = _enroll_full(app, client, tenant, username="boss4")

    with app.app_context(), _tenant_ctx(app, tenant):
        u = db.session.get(User, uid)
        assert u.totp_secret == secret
        assert RecoveryCode.query.filter_by(user_id=uid).count() == 10


def test_recovery_codes_shown_once(app, client, tenant, enforce_2fa):
    _enroll_full(app, client, tenant, username="boss5")

    r2 = client.get(
        "/auth/2fa/recovery-codes",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r2.status_code in (302, 303)


# ---------------------------------------------------------------------------
# Recovery code login
# ---------------------------------------------------------------------------


def test_recovery_code_login(app, client, tenant, enforce_2fa):
    _uid, _secret, codes = _enroll_full(app, client, tenant, username="boss6")
    plaintext = codes[0]

    client.get(
        "/auth/logout",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )

    r = _login_password_only(client, tenant["slug"], "boss6")
    _assert_login_redirects_to(r, "/auth/2fa")

    resp = client.post(
        "/auth/2fa/recovery",
        data={"code": plaintext},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert "/auth/2fa" not in resp.headers.get("Location", "")


def test_recovery_code_single_use(app, client, tenant):
    uid, _ = _make_user(app, tenant, username="boss7", role_name="tenant_admin")
    with app.app_context(), _tenant_ctx(app, tenant):
        secret = pyotp.random_base32()
        u = db.session.get(User, uid)
        u.totp_secret = secret
        db.session.commit()
        plaintext = RecoveryCodeService.generate(u)

    with app.app_context(), _tenant_ctx(app, tenant):
        u = db.session.get(User, uid)
        assert RecoveryCodeService.verify(u, plaintext[0]) is True
        assert RecoveryCodeService.verify(u, plaintext[0]) is False


# ---------------------------------------------------------------------------
# Disable
# ---------------------------------------------------------------------------


def test_disable_requires_password(app, client, tenant):
    uid, _ = _make_user(app, tenant, username="boss8", role_name="tenant_admin")

    with app.app_context(), _tenant_ctx(app, tenant):
        secret = pyotp.random_base32()
        u = db.session.get(User, uid)
        u.totp_secret = secret
        db.session.commit()

    r = _login_password_only(client, tenant["slug"], "boss8")
    _assert_login_redirects_to(r, "/auth/2fa")

    r = client.post(
        "/auth/2fa",
        data={"code": pyotp.TOTP(secret).now()},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303), f"2FA verification failed: {r.status_code} {r.data[:200]!r}"

    r = client.post(
        "/auth/2fa/disable",
        data={"password": "wrong"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert b"incorrect" in r.data.lower()

    with app.app_context(), _tenant_ctx(app, tenant):
        u = db.session.get(User, uid)
        assert u.totp_secret is not None, "secret should still be set"

    r = client.post(
        "/auth/2fa/disable",
        data={"password": "test-password-1"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303)

    with app.app_context(), _tenant_ctx(app, tenant):
        u = db.session.get(User, uid)
        assert u.totp_secret is None, "secret should have been cleared"
