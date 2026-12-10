"""Tests for RetentionService.purge_egress (ADR-0055 D10).

Mirrors test_retention_service.py structure. Sign-off case here:
  - Purge: old egress_events deleted, recent kept

Cross-tenant isolation and idempotency are added when purge_egress is
wired into run_all (the class-level contract that run_all establishes).
"""

from datetime import UTC, date, datetime, timedelta


def _mk_egress(app, tenant, *, age_days):
    """Create an egress_events row age_days in the past."""
    from flask import current_app

    from app.core.egress.schema import EgressEvent
    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db

    with current_app.app_context():
        set_platform_admin(True)
        try:
            when = datetime.now(UTC) - timedelta(days=age_days)
            row = EgressEvent(
                tenant_id=tenant["id"],
                method="POST",
                host="api.example.com",
                path="/test",
                status_code=200,
                duration_ms=10,
                bytes_sent=100,
                bytes_received=100,
                body_sha256="a" * 64,
                auth_present=True,
            )
            _db.session.add(row)
            _db.session.commit()
            _db.session.execute(
                _db.text("UPDATE egress_events SET created_at = :c WHERE id = :i"),
                {"c": when, "i": row.id},
            )
            _db.session.commit()
            return row.id
        finally:
            set_platform_admin(False)


def test_purge_egress_purges_expired_keeps_recent(app, tenant, seed_user):
    from flask import current_app

    from app.core.egress.schema import EgressEvent
    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        set_tenant,
    )
    from app.extensions import db as _db
    from app.platform.tenants.models import Tenant
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )

    old_id = _mk_egress(app, tenant, age_days=120)  # > 90d — purge
    recent_id = _mk_egress(app, tenant, age_days=30)  # < 90d — keep

    with current_app.app_context():
        clear_all()
        t = _db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            n = RetentionService.purge_egress(tenant["id"], date.today())
        finally:
            clear_all()

    assert n == 1, f"expected 1 row purged, got {n}"

    with current_app.app_context():
        set_platform_admin(True)
        try:
            remaining = {r.id for r in _db.session.query(EgressEvent).all()}
        finally:
            clear_all()

    assert old_id not in remaining, "old row should be purged"
    assert recent_id in remaining, "recent row should survive"


def test_purge_egress_idempotent(app, tenant, seed_user):
    """Same as_of twice: first purges 1, second purges 0 (D10/D12)."""
    from flask import current_app

    from app.core.tenancy.context import clear_all, set_tenant
    from app.extensions import db as _db
    from app.platform.tenants.models import Tenant
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )

    _mk_egress(app, tenant, age_days=120)

    with current_app.app_context():
        clear_all()
        t = _db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            n1 = RetentionService.purge_egress(tenant["id"], date.today())
            n2 = RetentionService.purge_egress(tenant["id"], date.today())
        finally:
            clear_all()

    assert n1 == 1
    assert n2 == 0


def test_run_all_aggregates_egress(app, tenant, seed_user):
    """run_all() return dict includes 'egress' key with correct count."""
    from flask import current_app

    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )

    _mk_egress(app, tenant, age_days=120)  # purged
    _mk_egress(app, tenant, age_days=30)  # kept

    with current_app.app_context():
        result = RetentionService.run_all(date.today())

    assert "egress" in result, f"run_all missing 'egress' key: {result.keys()}"
    assert result["egress"] == 1, f"expected egress=1, got {result['egress']}"


def test_purge_egress_scoped_to_tenant(app, tenant, seed_user):
    """Purge for acme leaves another tenant's old rows untouched."""
    from flask import current_app

    from app.core.egress.schema import EgressEvent
    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        set_tenant,
    )
    from app.extensions import db as _db
    from app.platform.tenants.models import Tenant
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )

    # Second tenant via raw insert. ProvisioningService seeds extra data
    # (admin users, default products) we don't want here.
    with current_app.app_context():
        set_platform_admin(True)
        try:
            beta = Tenant.query.filter_by(slug="egress-purge-scoped").first()
            if beta is None:
                beta = Tenant(slug="egress-purge-scoped", name="Egress Purge Scoped Test")
                _db.session.add(beta)
                _db.session.commit()
            beta_id = beta.id
        finally:
            clear_all()

    acme_old = _mk_egress(app, tenant, age_days=120)
    beta_old = _mk_egress(app, {"id": beta_id}, age_days=120)

    with current_app.app_context():
        clear_all()
        t = _db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            n = RetentionService.purge_egress(tenant["id"], date.today())
        finally:
            clear_all()

    assert n == 1, f"expected 1 acme row purged, got {n}"

    with current_app.app_context():
        set_platform_admin(True)
        try:
            remaining = {r.id for r in _db.session.query(EgressEvent).all()}
        finally:
            clear_all()

    assert acme_old not in remaining, "acme old row should be purged"
    assert beta_old in remaining, "beta old row must survive acme purge"
