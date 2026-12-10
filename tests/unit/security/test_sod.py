"""Unit tests for app.core.security.sod (ADR-0058 D2, D6).

Covers: mode read defaults, mode set with audit, graduation count.
Uses an _in_tenant context manager because _get_or_create_config and
_make_user commit + clear_tenant() -- subsequent operations need the
tenant context re-established.
"""

from contextlib import contextmanager

import pytest

from app.core.security.sod import (
    DEFAULT_GRADUATION_TRIGGER,
    SOD_FULL,
    SOD_LIMITED,
    SodError,
    current_sod_mode,
    is_graduation_eligible,
    privileged_user_count,
    set_sod_mode,
)
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant, TenantConfig
from app.tenants.audit.models import AuditLog
from app.tenants.identity.models import Role, User


@contextmanager
def _in_tenant(app, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            yield
        finally:
            clear_tenant()


def _get_or_create_config(app, tenant, settings=None):
    """Create or update the TenantConfig row. Returns the config id."""
    with _in_tenant(app, tenant):
        config = TenantConfig.query.filter_by(tenant_id=tenant["id"]).one_or_none()
        if config is None:
            config = TenantConfig(
                tenant_id=tenant["id"],
                settings=settings if settings is not None else {},
            )
            db.session.add(config)
            db.session.commit()
        elif settings is not None:
            config.settings = settings
            db.session.commit()
        return config.id


def _delete_config(app, tenant):
    """Remove the TenantConfig row (for 'no config' tests)."""
    with _in_tenant(app, tenant):
        TenantConfig.query.filter_by(tenant_id=tenant["id"]).delete()
        db.session.commit()


def _make_user(app, tenant, *, username, role_name, password="test-password-1", active=True):
    with _in_tenant(app, tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        assert role is not None, f"missing role: {role_name}"
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=active,
            )
            u.set_password(password)
            db.session.add(u)
        else:
            u.active = active
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.set_password(password)
        db.session.commit()
        return u.id


def _audit_count(tenant_id, action):
    return AuditLog.query.filter_by(
        action=action,
        tenant_id=tenant_id,
    ).count()


# ---------------------------------------------------------------------------
# current_sod_mode defaults
# ---------------------------------------------------------------------------


def test_defaults_when_config_absent(app, tenant):
    _delete_config(app, tenant)
    with _in_tenant(app, tenant):
        assert current_sod_mode(tenant["id"]) == SOD_LIMITED


def test_defaults_when_key_absent(app, tenant):
    _get_or_create_config(app, tenant, {"other_key": "x"})
    with _in_tenant(app, tenant):
        assert current_sod_mode(tenant["id"]) == SOD_LIMITED


def test_reads_full(app, tenant):
    _get_or_create_config(app, tenant, {"sod_operating_mode": "FULL"})
    with _in_tenant(app, tenant):
        assert current_sod_mode(tenant["id"]) == SOD_FULL


def test_reads_limited(app, tenant):
    _get_or_create_config(app, tenant, {"sod_operating_mode": "LIMITED"})
    with _in_tenant(app, tenant):
        assert current_sod_mode(tenant["id"]) == SOD_LIMITED


def test_defaults_when_invalid_value(app, tenant):
    _get_or_create_config(app, tenant, {"sod_operating_mode": "BOGUS"})
    with _in_tenant(app, tenant):
        assert current_sod_mode(tenant["id"]) == SOD_LIMITED


# ---------------------------------------------------------------------------
# set_sod_mode
# ---------------------------------------------------------------------------


def test_set_invalid_mode_raises(app, tenant):
    _get_or_create_config(app, tenant, {})
    with _in_tenant(app, tenant):
        with pytest.raises(SodError) as exc:
            set_sod_mode(tenant["id"], "BOGUS")
        assert exc.value.code == "invalid_mode"


def test_set_mode_no_config_raises(app, tenant):
    _delete_config(app, tenant)
    with _in_tenant(app, tenant):
        with pytest.raises(SodError) as exc:
            set_sod_mode(tenant["id"], SOD_FULL)
        assert exc.value.code == "config_not_found"


def test_set_mode_writes_settings(app, tenant):
    _get_or_create_config(app, tenant, {})
    with _in_tenant(app, tenant):
        set_sod_mode(tenant["id"], SOD_FULL)
        db.session.commit()
        config = TenantConfig.query.filter_by(tenant_id=tenant["id"]).one()
        assert config.settings.get("sod_operating_mode") == SOD_FULL


def test_set_mode_emits_audit(app, tenant):
    _get_or_create_config(app, tenant, {})
    with _in_tenant(app, tenant):
        before = _audit_count(tenant["id"], "sod.mode_changed")
        set_sod_mode(tenant["id"], SOD_FULL)
        db.session.commit()
        after = _audit_count(tenant["id"], "sod.mode_changed")
        assert after == before + 1


def test_set_mode_same_mode_noop(app, tenant):
    _get_or_create_config(app, tenant, {"sod_operating_mode": SOD_LIMITED})
    with _in_tenant(app, tenant):
        before = _audit_count(tenant["id"], "sod.mode_changed")
        set_sod_mode(tenant["id"], SOD_LIMITED)
        db.session.commit()
        after = _audit_count(tenant["id"], "sod.mode_changed")
        assert after == before


# ---------------------------------------------------------------------------
# privileged_user_count / graduation
# ---------------------------------------------------------------------------


def test_privileged_count_zero(app, tenant):
    with _in_tenant(app, tenant):
        # Delete any existing non-platform users for this tenant
        User.query.filter_by(tenant_id=tenant["id"]).update(
            {"active": False}, synchronize_session=False
        )
        db.session.commit()
        assert privileged_user_count(tenant["id"]) == 0


def test_privileged_count_active_only(app, tenant):
    with _in_tenant(app, tenant):
        User.query.filter_by(tenant_id=tenant["id"]).update(
            {"active": False}, synchronize_session=False
        )
        db.session.commit()
    _make_user(app, tenant, username="sod_act1", role_name="teller", active=True)
    _make_user(app, tenant, username="sod_ina1", role_name="teller", active=False)
    with _in_tenant(app, tenant):
        # Only the active one counts
        assert privileged_user_count(tenant["id"]) == 1


def test_privileged_count_non_privileged_role_excluded(app, tenant):
    with _in_tenant(app, tenant):
        User.query.filter_by(tenant_id=tenant["id"]).update(
            {"active": False}, synchronize_session=False
        )
        db.session.commit()
    # loan_officer is NOT in PRIVILEGED_ROLES
    _make_user(app, tenant, username="sod_lo1", role_name="loan_officer")
    with _in_tenant(app, tenant):
        assert privileged_user_count(tenant["id"]) == 0


def test_graduation_eligibility_boundary(app, tenant):
    with _in_tenant(app, tenant):
        User.query.filter_by(tenant_id=tenant["id"]).update(
            {"active": False}, synchronize_session=False
        )
        db.session.commit()
    # 2 privileged users -> below default trigger 3
    _make_user(app, tenant, username="sod_g1", role_name="teller")
    _make_user(app, tenant, username="sod_g2", role_name="accountant")
    with _in_tenant(app, tenant):
        assert privileged_user_count(tenant["id"]) == 2
        assert is_graduation_eligible(tenant["id"]) is False
        assert is_graduation_eligible(tenant["id"], trigger=2) is True
    # 3rd privileged user -> eligible at default trigger
    _make_user(app, tenant, username="sod_g3", role_name="manager")
    with _in_tenant(app, tenant):
        assert privileged_user_count(tenant["id"]) == 3
        assert is_graduation_eligible(tenant["id"]) is True
        assert is_graduation_eligible(tenant["id"], trigger=DEFAULT_GRADUATION_TRIGGER) is True
