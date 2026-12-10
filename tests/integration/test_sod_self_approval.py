"""Self-approval behavior under each operating mode (ADR-0058 D7).

Direct tests of approval_service._self_approval_allowed -- the exact
function whose semantics changed when allow_self_approval_small was
retired. Proves the mode gate without booting the full loan-application
state machine (which would obscure the property being tested).

Four assertions:
  - LIMITED mode + tenant_admin + small tier  -> allowed
  - FULL mode    + tenant_admin + small tier  -> refused
  - LIMITED mode + non-admin    + small tier  -> refused
  - LIMITED mode + tenant_admin + large tier  -> refused
"""

from contextlib import contextmanager
from types import SimpleNamespace

from app.core.security.sod import SOD_FULL, SOD_LIMITED
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant, TenantConfig
from app.tenants.loans.services import approval_service


@contextmanager
def _in_tenant(app, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            yield
        finally:
            clear_tenant()


def _set_config(app, tenant, settings):
    with _in_tenant(app, tenant):
        config = TenantConfig.query.filter_by(tenant_id=tenant["id"]).one_or_none()
        if config is None:
            config = TenantConfig(
                tenant_id=tenant["id"],
                settings=settings,
            )
            db.session.add(config)
        else:
            config.settings = settings
        db.session.commit()


def _actor(role_name="tenant_admin"):
    return SimpleNamespace(role=SimpleNamespace(name=role_name))


def _application(tenant_id, submitted_by=1):
    return SimpleNamespace(
        tenant_id=tenant_id,
        submitted_by=submitted_by,
    )


def test_self_approval_allowed_in_limited_for_tenant_admin(app, tenant):
    _set_config(app, tenant, {"sod_operating_mode": SOD_LIMITED})
    with _in_tenant(app, tenant):
        allowed = approval_service._self_approval_allowed(
            _actor("tenant_admin"),
            _application(tenant["id"]),
            approval_service.TIER_SMALL,
        )
    assert allowed is True


def test_self_approval_refused_in_full_for_tenant_admin(app, tenant):
    _set_config(app, tenant, {"sod_operating_mode": SOD_FULL})
    with _in_tenant(app, tenant):
        allowed = approval_service._self_approval_allowed(
            _actor("tenant_admin"),
            _application(tenant["id"]),
            approval_service.TIER_SMALL,
        )
    assert allowed is False


def test_self_approval_refused_for_non_admin_in_limited(app, tenant):
    _set_config(app, tenant, {"sod_operating_mode": SOD_LIMITED})
    with _in_tenant(app, tenant):
        allowed = approval_service._self_approval_allowed(
            _actor("manager"),
            _application(tenant["id"]),
            approval_service.TIER_SMALL,
        )
    assert allowed is False


def test_self_approval_refused_for_large_tier_in_limited(app, tenant):
    _set_config(app, tenant, {"sod_operating_mode": SOD_LIMITED})
    with _in_tenant(app, tenant):
        allowed = approval_service._self_approval_allowed(
            _actor("tenant_admin"),
            _application(tenant["id"]),
            approval_service.TIER_LARGE,
        )
    assert allowed is False
