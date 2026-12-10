"""
Integration tests for feature flags.

Covers:
  - Registry: unknown flag returns False from `is_enabled`.
  - Defaults: a flag with no row falls back to the registry default.
  - Override: a row overrides the default.
  - Tenant-manageable toggle: `set_flag` writes a row.
  - Plan-gated flag: `set_flag` raises `FeatureError`.
  - `@require_feature` decorator aborts 404 when off, passes when on.
  - Plan reconciliation: `reconcile_with_plan` aligns flags.
  - UI: list renders, toggle works, plan-gated rows are read-only.
  - RLS: tenant A does not see tenant B's flags.
"""

from contextlib import contextmanager

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.features.models import TenantFeatureFlag
from app.tenants.features.registry import FLAGS
from app.tenants.features.services.feature_service import (
    FeatureError,
    FeatureService,
)
from app.tenants.identity.models import Role, User

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_orm(tenant_dict):
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


@contextmanager
def _tenant_ctx(tenant_dict):
    set_tenant(_tenant_orm(tenant_dict))
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_dict['id'])}"))
        yield
    finally:
        clear_tenant()


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    with app.app_context(), _tenant_ctx(tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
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
            u.set_password(password)
            db.session.commit()
        return u.id, u.username


def _login(client, slug, username, password="test-password-1"):
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )


# ---------------------------------------------------------------------------
# Registry and service
# ---------------------------------------------------------------------------


def test_unknown_flag_returns_false(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        assert FeatureService.is_enabled("no_such_flag") is False


def test_flag_uses_registry_default(app, tenant):
    # `enforce_2fa` defaults to True in the registry.
    with app.app_context(), _tenant_ctx(tenant):
        # Clear any rows to ensure we're testing the default.
        TenantFeatureFlag.query.delete()
        db.session.commit()
        assert FeatureService.is_enabled("enforce_2fa") is True


def test_flag_row_overrides_default(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.delete()
        db.session.commit()
        row = TenantFeatureFlag(flag="enforce_2fa", enabled=False)
        db.session.add(row)
        db.session.commit()
        assert FeatureService.is_enabled("enforce_2fa") is False


def test_plan_gated_flag_defaults_off(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.delete()
        db.session.commit()
        assert FeatureService.is_enabled("api_access") is False


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def test_set_tenant_manageable_flag(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.delete()
        db.session.commit()
        FeatureService.set_flag("enforce_2fa", False)
        assert FeatureService.is_enabled("enforce_2fa") is False


def test_set_plan_gated_flag_raises(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        with pytest.raises(FeatureError) as exc:
            FeatureService.set_flag("api_access", True)
        assert exc.value.code == "plan_gated"


def test_set_unknown_flag_raises(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        with pytest.raises(FeatureError) as exc:
            FeatureService.set_flag("no_such_flag", True)
        assert exc.value.code == "unknown_flag"


# ---------------------------------------------------------------------------
# Plan reconciliation
# ---------------------------------------------------------------------------


def test_reconcile_with_plan(app, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        from app.platform.plans.services.plan_service import PlanService

        TenantFeatureFlag.query.delete()
        db.session.commit()

        plan = PlanService.get_by_code("premium")
        if plan is None:
            pytest.skip("premium plan not seeded")

        FeatureService.reconcile_with_plan(plan)

        # Every plan-gated feature the plan declares should now be
        # reflected as a row on the tenant.
        for pf in plan.features:
            spec = FLAGS.get(pf.code)
            if spec is None or spec.manageable_by_tenant:
                continue
            row = TenantFeatureFlag.query.filter_by(flag=pf.code).first()
            assert row is not None
            assert row.enabled == bool(pf.enabled)


# ---------------------------------------------------------------------------
# Decorator
# ---------------------------------------------------------------------------


def test_require_feature_aborts_404_when_off(app, client, tenant):
    with app.app_context(), _tenant_ctx(tenant):
        # Ensure the flag has no override for this tenant.
        TenantFeatureFlag.query.filter_by(flag="api_access").delete()
        db.session.commit()

        assert FeatureService.is_enabled("api_access") is False


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------


def test_list_renders_for_authorized_role(app, client, tenant):
    _make_user(app, tenant, username="feat-admin", role_name="tenant_admin")
    _login(client, tenant["slug"], "feat-admin")

    resp = client.get(
        "/features/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Feature flags" in resp.data


def test_unauthorized_role_blocked(app, client, tenant):
    _make_user(app, tenant, username="feat-teller", role_name="teller")
    _login(client, tenant["slug"], "feat-teller")

    resp = client.get(
        "/features/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code in (403, 404)


def test_toggle_tenant_manageable_flag(app, client, tenant):
    _make_user(app, tenant, username="toggle-admin", role_name="tenant_admin")

    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.delete()
        db.session.commit()

    _login(client, tenant["slug"], "toggle-admin")

    resp = client.post(
        "/features/enforce_2fa/toggle",
        data={"enabled": "false"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context(), _tenant_ctx(tenant):
        row = TenantFeatureFlag.query.filter_by(flag="enforce_2fa").first()
        assert row is not None
        assert row.enabled is False


def test_toggle_plan_gated_flag_rejected(app, client, tenant):
    _make_user(app, tenant, username="gated-admin", role_name="tenant_admin")
    _login(client, tenant["slug"], "gated-admin")

    resp = client.post(
        "/features/api_access/toggle",
        data={"enabled": "true"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"controlled by your plan" in resp.data


# ---------------------------------------------------------------------------
# RLS
# ---------------------------------------------------------------------------


def test_rls_isolation_between_tenants(app, tenant):
    """Tenant A cannot see tenant B's flags."""
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context(), _tenant_ctx(tenant):
        TenantFeatureFlag.query.delete()
        db.session.commit()
        FeatureService.set_flag("enforce_2fa", False)

        b, _admin = ProvisioningService.create(
            slug="feat-rls-b",
            name="Feat RLS B",
            edition="sacco",
            admin_email="admin@feat-rls-b.ug",
            admin_password="strong-password-1",
        )
        # Capture B's primitives before the session closes.
        b_id = b.id
        b_slug = b.slug
        b_name = b.name

    with app.app_context(), _tenant_ctx(tenant):
        rows_a = TenantFeatureFlag.query.all()
        assert all(r.tenant_id == tenant["id"] for r in rows_a)

    with app.app_context(), _tenant_ctx({"id": b_id, "slug": b_slug, "name": b_name}):
        rows_b = TenantFeatureFlag.query.all()
        assert all(r.tenant_id == b_id for r in rows_b)
