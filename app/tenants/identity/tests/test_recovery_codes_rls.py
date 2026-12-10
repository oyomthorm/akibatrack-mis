"""RLS tests for recovery codes (Phase 9.1 fix).

Verifies that platform admins (users.tenant_id = NULL) can enroll 2FA
recovery codes under the strict RLS policy, and that NULL-tenant rows
remain invisible to any tenant.

Context: migration 0054 dropped NOT NULL on recovery_codes.tenant_id
(and the matching model edit in app/tenants/identity/models.py). RLS
policy unchanged from migration 0011 (is_platform_admin='true' OR
tenant_id = current_tenant). The is_platform_admin flag is raised by
RecoveryCodeService for the two unauthenticated flows (2FA enroll,
2FA challenge via recovery code) via the _platform_admin_context
helper.

Test pattern: capture uid / tid as ints BEFORE any commit or context
switch, because Flask-SQLAlchemy's expire_on_commit expires objects and
subsequent reloads are RLS-filtered.
"""

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_platform_admin,
    clear_tenant,
    set_platform_admin,
)
from app.extensions import db as _db
from app.tenants.identity.models import RecoveryCode, Role, User
from app.tenants.identity.services.recovery_code_service import (
    RecoveryCodeService,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _activate(tenant_obj_or_id):
    from app.core.tenancy.context import set_tenant as ctx_set_tenant

    ctx_set_tenant(tenant_obj_or_id)
    tid = tenant_obj_or_id.id if hasattr(tenant_obj_or_id, "id") else int(tenant_obj_or_id)
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))


def _deactivate():
    clear_tenant()
    _db.session.execute(text("SET LOCAL app.current_tenant = ''"))


def _activate_pa():
    set_platform_admin(True)
    _db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))


def _deactivate_pa():
    clear_platform_admin()
    _db.session.execute(text("SET LOCAL app.is_platform_admin = 'false'"))


def _ensure_tenant(slug):
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    t = Tenant.query.filter_by(slug=slug).first()
    if t is None:
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=f"{slug.title()} SACCO",
            edition="sacco",
            admin_email=f"admin@{slug}.ug",
            admin_password="strong-password-1",
        )
    return t


def _make_platform_admin(db_session, suffix):
    role = Role.query.filter_by(name="platform_admin", tenant_id=None).first()
    if role is None:
        pytest.skip("no platform_admin role seeded")
    username = f"pa_recovery_{suffix}"
    u = User.query.filter_by(username=username).first()
    if u is None:
        u = User(
            tenant_id=None,
            username=username,
            email=f"{username}@test.local",
            role_id=role.id,
            active=True,
        )
        u.set_password("pa-password-1")
        db_session.add(u)
        db_session.flush()
    return u


def _make_tenant_user(db_session, tenant_id, username):
    role = Role.query.filter_by(name="manager", tenant_id=None).first()
    u = User.query.filter_by(username=username).first()
    if u is None:
        u = User(
            tenant_id=tenant_id,
            username=username,
            email=f"{username}@test.local",
            role_id=role.id,
            active=True,
        )
        u.set_password("tu-password-1")
        db_session.add(u)
        db_session.flush()
    return u


def _fresh_user(uid):
    """Re-fetch a user. Caller must be in a context that permits the read."""
    _db.session.expire_all()
    return _db.session.get(User, uid)


# ---------------------------------------------------------------------------
# Platform admin enrollment
# ---------------------------------------------------------------------------


class TestPlatformAdminEnroll:
    def test_platform_admin_can_generate(self, db_session, tenant):
        _deactivate()
        _deactivate_pa()
        u = _make_platform_admin(db_session, suffix="generate")
        uid = u.id
        assert u.tenant_id is None

        codes = RecoveryCodeService.generate(u)
        assert len(codes) == 10

        _activate_pa()
        try:
            n = RecoveryCode.query.filter_by(user_id=uid).count()
        finally:
            _deactivate_pa()
        assert n == 10, f"expected 10 stored codes, got {n}"

    def test_platform_admin_can_verify(self, db_session, tenant):
        _deactivate()
        _deactivate_pa()
        u = _make_platform_admin(db_session, suffix="verify")
        uid = u.id
        codes = RecoveryCodeService.generate(u)
        raw = codes[0].replace("-", "")

        _activate_pa()
        try:
            assert RecoveryCodeService.verify(_fresh_user(uid), raw) is True
            assert RecoveryCodeService.verify(_fresh_user(uid), raw) is False
        finally:
            _deactivate_pa()


# ---------------------------------------------------------------------------
# Cross-tenant isolation
# ---------------------------------------------------------------------------


class TestPlatformAdminIsolation:
    def test_tenant_cannot_see_platform_admin_codes(self, db_session, tenant):
        _deactivate()
        _deactivate_pa()
        u_pa = _make_platform_admin(db_session, suffix="isolation")
        uid_pa = u_pa.id
        RecoveryCodeService.generate(u_pa)

        a = _ensure_tenant("acme")
        _activate(a)
        try:
            n = _db.session.execute(
                text("SELECT COUNT(*) FROM recovery_codes WHERE user_id = :u"),
                {"u": uid_pa},
            ).scalar()
        finally:
            _deactivate()
        assert n == 0, f"tenant {a.id} sees {n} platform-admin recovery codes"


class TestTenantUserIsolation:
    def test_tenant_user_self_visible(self, db_session, tenant):
        _deactivate_pa()
        a = _ensure_tenant("acme")
        _activate(a)
        try:
            u = _make_tenant_user(db_session, a.id, "tu_self_visible")
            uid = u.id
            codes = RecoveryCodeService.generate(u)
            assert len(codes) == 10
            n = RecoveryCode.query.filter_by(user_id=uid).count()
        finally:
            _deactivate()
        assert n == 10, f"expected 10 stored codes, got {n}"

    def test_cross_tenant_isolation(self, db_session, tenant):
        _deactivate_pa()
        a = _ensure_tenant("acme")
        b = _ensure_tenant("beta")

        _activate(a)
        try:
            u_a = _make_tenant_user(db_session, a.id, "tu_iso_a")
            uid_a = u_a.id
            RecoveryCodeService.generate(u_a)
        finally:
            _deactivate()

        _activate(b)
        try:
            n = _db.session.execute(
                text("SELECT COUNT(*) FROM recovery_codes WHERE user_id = :u"),
                {"u": uid_a},
            ).scalar()
        finally:
            _deactivate()
        assert n == 0, f"tenant {b.id} sees {n} of tenant {a.id}'s codes"
