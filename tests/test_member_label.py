"""Tests for tenant member vocabulary (ADR-0053 D14, Phase 10.5b-1)."""

import uuid

from sqlalchemy import text

from app.extensions import db


def _provision_tenant(app, edition: str) -> int:
    """Create a fresh tenant of the requested edition. Returns tenant id."""
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    slug = f"test-{edition}-{uuid.uuid4().hex[:8]}"
    with app.app_context():
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=f"Test {edition}",
            edition=edition,
            admin_email=f"admin@{slug}.test",
            admin_password="test-password-123",
        )
        return t.id


def _tenant_ctx(app, tenant_id: int):
    """Push tenant into contextvar + SET LOCAL for RLS-scoped reads.

    Matches the codebase pattern (conftest.py:510, cli.py:793):
    SET LOCAL takes a literal, not a bind parameter, so the id is
    interpolated via f-string. tenant_id is an int from a PK.
    """
    from contextlib import contextmanager

    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant

    @contextmanager
    def _cm():
        with app.app_context():
            local_t = db.session.get(Tenant, tenant_id)
            set_tenant(local_t)
            try:
                db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
                yield local_t
            finally:
                clear_tenant()

    return _cm()


def _set_tenant_local(tenant_id: int) -> None:
    """Re-issue SET LOCAL after a commit drops the RLS context."""
    db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def test_sacco_default(app):
    from app.core.utils.member_labels import member_label, member_label_plural

    tid = _provision_tenant(app, "sacco")
    with _tenant_ctx(app, tid):
        assert member_label() == "Member"
        assert member_label_plural() == "Members"


def test_moneylender_default(app):
    from app.core.utils.member_labels import member_label, member_label_plural

    tid = _provision_tenant(app, "moneylender")
    with _tenant_ctx(app, tid):
        assert member_label() == "Customer"
        assert member_label_plural() == "Customers"


def test_group_default(app):
    from app.core.utils.member_labels import member_label, member_label_plural

    tid = _provision_tenant(app, "group")
    with _tenant_ctx(app, tid):
        assert member_label() == "Member"
        assert member_label_plural() == "Members"


def test_no_tenant_context_falls_back_to_sacco(app):
    from app.core.utils.member_labels import member_label

    with app.app_context():
        assert member_label() == "Member"


def test_settings_override_round_trip(app):
    from app.core.utils.member_labels import member_label
    from app.platform.tenants.models import TenantConfig

    tid = _provision_tenant(app, "sacco")
    with _tenant_ctx(app, tid):
        cfg = db.session.query(TenantConfig).filter_by(tenant_id=tid).one()
        s = dict(cfg.settings or {})
        s["member_label"] = "Client"
        cfg.settings = s
        db.session.commit()
        _set_tenant_local(tid)
        assert member_label() == "Client"


def test_settings_is_none_falls_back_to_edition(app):
    """settings column is nullable; reader must not crash."""
    from app.core.utils.member_labels import member_label
    from app.platform.tenants.models import TenantConfig

    tid = _provision_tenant(app, "moneylender")
    with _tenant_ctx(app, tid):
        cfg = db.session.query(TenantConfig).filter_by(tenant_id=tid).one()
        cfg.settings = None
        db.session.commit()
        _set_tenant_local(tid)
        assert member_label() == "Customer"


def test_tenant_member_label_returns_target_vocab(app):
    """tenant_member_label(t) reads the passed tenant's config, not the
    current context. Verifies the platform-admin cross-tenant case from
    debt [86]: a sacco-context session inspecting a moneylender tenant
    gets "Customer"/"Customers" for that tenant."""
    from app.core.utils.member_labels import (
        tenant_member_label,
        tenant_member_label_plural,
    )
    from app.platform.tenants.models import Tenant

    ml_tid = _provision_tenant(app, "moneylender")
    sacco_tid = _provision_tenant(app, "sacco")

    with app.app_context():
        ml_tenant = db.session.get(Tenant, ml_tid)
        sacco_tenant = db.session.get(Tenant, sacco_tid)

        # No tenant context set; member_label() would fall back to sacco.
        # tenant_member_label(ml_tenant) must read ml_tenant's config.
        assert tenant_member_label(ml_tenant) == "Customer", (
            f"tenant_member_label(moneylender tenant) = "
            f"{tenant_member_label(ml_tenant)!r}, expected 'Customer'"
        )
        assert tenant_member_label_plural(ml_tenant) == "Customers"
        assert tenant_member_label(sacco_tenant) == "Member"
        assert tenant_member_label_plural(sacco_tenant) == "Members"


def test_tenant_member_label_none_and_missing_config(app):
    """Edge cases: None tenant, and tenant with settings=None. Both must
    fall back to the edition default without raising."""
    from app.core.utils.member_labels import tenant_member_label
    from app.platform.tenants.models import Tenant, TenantConfig

    assert tenant_member_label(None) == "Member"

    tid = _provision_tenant(app, "moneylender")
    with app.app_context():
        t = db.session.get(Tenant, tid)
        cfg = db.session.query(TenantConfig).filter_by(tenant_id=tid).one()
        cfg.settings = None
        db.session.commit()
        assert tenant_member_label(t) == "Customer"
