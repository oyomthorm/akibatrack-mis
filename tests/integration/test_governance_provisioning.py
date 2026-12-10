"""Provisioning-hook tests for _seed_default_governance_catalogues
(Phase 10.3a Session 3, ADR-0057 D3/D4).

Post-state assertions only: the tests do not assume the tenant starts
without catalogues (conftest may have called provision_tenant, which
now seeds them). Idempotency is verified explicitly by calling the
function twice and checking counts are stable.
"""

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.core.tenancy.provisioning import (
    _seed_default_governance_catalogues,
)
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.governance.models import (
    BodyCatalogue,
    PositionCatalogue,
)


def _run(app, tenant, *, flush_only=False):
    """Call the seeder inside a proper tenant context. Commits unless
    flush_only=True (used by the idempotency test to check state twice
    without an intermediate commit boundary)."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            _seed_default_governance_catalogues(tenant["id"])
            if flush_only:
                db.session.flush()
            else:
                db.session.commit()
        finally:
            clear_tenant()


def test_seed_creates_uganda_statutory_bodies(app, tenant):
    _run(app, tenant)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            for code in ("BOARD", "SUPERVISORY", "VETTING"):
                row = BodyCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                    code=code,
                ).one_or_none()
                assert row is not None, f"missing body: {code}"
                assert row.requires_tenant_config is False, f"{code} should be enabled by default"
                assert row.jurisdiction == "UG"
        finally:
            clear_tenant()


def test_seed_creates_optional_and_kenya_with_config_flag(app, tenant):
    _run(app, tenant)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            for code, juris in (
                ("EDUCATION", "UG"),
                ("FINANCE_ADMIN", "UG"),
                ("CREDIT", "KE"),
                ("AUDIT", "KE"),
            ):
                row = BodyCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                    code=code,
                ).one_or_none()
                assert row is not None, f"missing body: {code}"
                assert (
                    row.requires_tenant_config is True
                ), f"{code} should require per-tenant config"
                assert row.jurisdiction == juris
        finally:
            clear_tenant()


def test_seed_creates_standard_positions(app, tenant):
    _run(app, tenant)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            for code in ("CHAIR", "VICE_CHAIR", "TREASURER", "SECRETARY", "MEMBER"):
                row = PositionCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                    code=code,
                ).one_or_none()
                assert row is not None, f"missing position: {code}"
                assert row.is_standard is True
            # Officers require board membership; MEMBER does not
            for code in ("CHAIR", "VICE_CHAIR", "TREASURER", "SECRETARY"):
                row = PositionCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                    code=code,
                ).one()
                assert row.is_officer is True
                assert row.requires_board_membership is True
            member = PositionCatalogue.query.filter_by(
                tenant_id=tenant["id"],
                code="MEMBER",
            ).one()
            assert member.is_officer is False
            assert member.requires_board_membership is False
        finally:
            clear_tenant()


def test_seed_is_idempotent(app, tenant):
    _run(app, tenant)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            bodies_before = BodyCatalogue.query.filter_by(
                tenant_id=tenant["id"],
            ).count()
            positions_before = PositionCatalogue.query.filter_by(
                tenant_id=tenant["id"],
            ).count()
        finally:
            clear_tenant()

    _run(app, tenant)

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            assert (
                BodyCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                ).count()
                == bodies_before
            )
            assert (
                PositionCatalogue.query.filter_by(
                    tenant_id=tenant["id"],
                ).count()
                == positions_before
            )
        finally:
            clear_tenant()
