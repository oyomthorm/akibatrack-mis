"""
Tests for AuthService.authenticate().

The `tenant` fixture returns a dict of primitives. `AuthService` and
the ORM work with the loaded `Tenant` object, so `_tenant_orm()` loads
it from the dict.

Return-shape of `authenticate()`:
    (user, status, cached)
      - On success:   (user_orm, "ok", (user_id, role_name, totp_secret))
      - On failure:   (None, "invalid", None)
      - When locked:  (None, "locked", None)

IMPORTANT — tenant context:
    All queries against tenant-scoped tables must run with the tenant
    context set, or RLS hides the rows. `_setup_user()` opens the
    context, but `AuthService.authenticate()` and post-login reads
    also need it. The `_tenant_context()` context manager below sets
    it for the whole test body.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.identity.services.auth_service import AuthService


def _tenant_orm(tenant_dict):
    """Load the ORM Tenant object for use with `set_tenant()`."""
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


@contextmanager
def _tenant_context(tenant_dict):
    """Set the tenant context for the duration of the `with` block.

    Reentrant: nested blocks restore the previous contextvar on exit
    instead of clearing it unconditionally. `_setup_user` opens a
    context nested inside the test's own context; without save/restore,
    the inner exit wipes the outer context's state and RLS then hides
    the user rows.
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


def _setup_user(tenant, *, username="tester", password="strong-password-1"):
    """Create or reset a manager user under `tenant`.

    Returns ``(user_id, username)`` — never the ORM object. The commit
    below expires every attribute on the instance; reading it after
    the context is cleared triggers a refresh SELECT that RLS rejects
    and raises ObjectDeletedError. Capturing the primitives avoids
    that.
    """
    with _tenant_context(tenant):
        existing = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if existing is None:
            role = Role.query.filter_by(name="manager", tenant_id=None).first()
            existing = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
            )
            existing.set_password(password)
            db.session.add(existing)
            db.session.commit()
        else:
            existing.active = True
            existing.deleted_at = None
            existing.failed_logins = 0
            existing.locked_until = None
            existing.last_login_at = None
            existing.last_login_ip = None
            existing.set_password(password)
            db.session.commit()

        return existing.id, existing.username


# ---------------------------------------------------------------------------
# Success path
# ---------------------------------------------------------------------------


def test_authenticate_success_returns_three_tuple(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert status == "ok"
        assert user is not None
        assert cached is not None
        assert cached[0] == uid
        assert cached[1] == "manager"


def test_authenticate_success_cached_values_are_correct(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert status == "ok"
        cached_uid, role_name, totp_secret = cached
        assert cached_uid == uid
        assert role_name == "manager"
        assert totp_secret is None  # not configured in tests


def test_authenticate_success_does_not_raise_on_attribute_read_after(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        cached_uid, role_name, totp_secret = cached
        assert isinstance(cached_uid, int)
        assert isinstance(role_name, str)


def test_authenticate_updates_login_metadata(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="10.0.0.1",
        )

        db.session.expire_all()
        u = db.session.get(User, uid)
        assert u is not None, "user not visible — RLS context lost?"
        assert u.last_login_at is not None
        assert u.last_login_ip == "10.0.0.1"


def test_authenticate_resets_failed_logins(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        # Simulate prior failures.
        u = db.session.get(User, uid)
        u.failed_logins = 3
        db.session.commit()

        AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        db.session.expire_all()
        u = db.session.get(User, uid)
        assert u is not None
        assert u.failed_logins == 0


# ---------------------------------------------------------------------------
# Failure paths
# ---------------------------------------------------------------------------


def test_authenticate_wrong_password_returns_invalid(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="wrong-password",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert user is None
        assert status == "invalid"
        assert cached is None


def test_authenticate_wrong_password_increments_counter(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        AuthService.authenticate(
            username="tester",
            password="wrong-password",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        db.session.expire_all()
        u = db.session.get(User, uid)
        assert u is not None
        assert u.failed_logins == 1


def test_authenticate_locks_after_five_failures(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        for _ in range(5):
            AuthService.authenticate(
                username="tester",
                password="wrong-password",
                tenant_id=tenant["id"],
                ip="127.0.0.1",
            )

        db.session.expire_all()
        u = db.session.get(User, uid)
        assert u is not None
        assert u.locked_until is not None
        assert u.locked_until > datetime.now(UTC)


def test_authenticate_locked_account_returns_locked(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        u = db.session.get(User, uid)
        u.locked_until = datetime.now(UTC) + timedelta(minutes=10)
        db.session.commit()

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        # Even the correct password is rejected while locked.
        assert user is None
        assert status == "locked"
        assert cached is None


def test_authenticate_expired_lock_allows_login(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        u = db.session.get(User, uid)
        u.locked_until = datetime.now(UTC) - timedelta(minutes=1)
        db.session.commit()

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert status == "ok"
        assert user is not None


def test_authenticate_unknown_username_returns_invalid(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="nobody",
            password="whatever",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert user is None
        assert status == "invalid"
        assert cached is None


def test_authenticate_inactive_user_returns_invalid(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        u = db.session.get(User, uid)
        u.active = False
        db.session.commit()

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert user is None
        assert status == "invalid"
        assert cached is None


def test_authenticate_deleted_user_returns_invalid(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        u = db.session.get(User, uid)
        u.deleted_at = datetime.now(UTC)
        db.session.commit()

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert user is None
        assert status == "invalid"
        assert cached is None


# ---------------------------------------------------------------------------
# Tenant scoping
# ---------------------------------------------------------------------------


def test_authenticate_wrong_tenant_rejected(app, tenant):
    """A user created under `tenant` must not authenticate under another."""
    with app.app_context(), _tenant_context(tenant):
        _setup_user(tenant)  # creates "tester" under `tenant`

        from tests.factories.tenant import make_tenant

        other = make_tenant(slug="other-tenant-auth")

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=other.id,
            ip="127.0.0.1",
        )

        assert user is None
        assert status == "invalid"
        assert cached is None


# ---------------------------------------------------------------------------
# Cached tuple contract
# ---------------------------------------------------------------------------


def test_authenticate_cached_tuple_unpackable(app, tenant):
    with app.app_context(), _tenant_context(tenant):
        uid, _ = _setup_user(tenant)

        user, status, cached = AuthService.authenticate(
            username="tester",
            password="strong-password-1",
            tenant_id=tenant["id"],
            ip="127.0.0.1",
        )

        assert status == "ok"
        assert user is not None
        cached_uid, role_name, totp_secret = cached
        assert cached_uid == uid
        assert role_name == "manager"
