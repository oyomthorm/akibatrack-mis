"""ADR-0044 D12 sign-off: RLS on accounting_periods.

The production migration 0042_period_close enables and forces
row-level security with a strict tenant policy. This test asserts
that state and that cross-tenant isolation actually holds under
raw SQL, bypassing the ORM TenantMixin filter so only the pg
policy can plug the leak.

Follows the pattern of tests/integration/test_rls_group_tables.py:
fixed-slug probe tenant (the central wipe does not cover the
tenants table); raw SQL SELECT under a different tenant GUC;
control read under the owner GUC to prove the isolation is
bidirectional.
"""

from datetime import date

from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db


def test_accounting_periods_has_enforced_rls(app):
    """RLS on accounting_periods is ENABLEd, FORCEd, and has a policy."""
    with app.app_context():
        row = db.session.execute(
            text(
                "SELECT cls.relrowsecurity, cls.relforcerowsecurity,"
                " (SELECT COUNT(*) FROM pg_policy p WHERE p.polrelid = cls.oid)"
                " FROM pg_class cls"
                " WHERE cls.relname = 'accounting_periods'"
                " AND cls.relkind = 'r'"
            )
        ).one()
    enabled, forced, policy_count = row
    assert enabled, "RLS not ENABLEd on accounting_periods"
    assert forced, "RLS not FORCEd on accounting_periods"
    assert policy_count >= 1, (
        f"no pg_policy on accounting_periods (count={policy_count}); "
        "RLS is a no-op without a policy"
    )


def _tenant_orm(tenant_dict):
    """Load the ORM Tenant object for use_tenant().

    Caller must already be inside an app context.
    """
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


def _probe_tenant(app):
    """Second tenant for cross-tenant testing. Fixed slug -> reused."""
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        slug = "rls-period-probe"
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _ = ProvisioningService.create(
                slug=slug,
                name="RLS Period Probe",
                edition="sacco",
                admin_email="rls-period@probe.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


def test_period_invisible_to_other_tenant_via_raw_sql(app, tenant):
    """A period owned by tenant A is invisible under tenant B GUC."""
    with app.app_context():
        with use_tenant(_tenant_orm(tenant)):
            row = db.session.execute(
                text(
                    "INSERT INTO accounting_periods"
                    " (tenant_id, period_type, start_date, end_date,"
                    "  label, status, created_at, updated_at)"
                    " VALUES"
                    " (:tid, 'month', DATE '2099-01-01',"
                    "  DATE '2099-01-31', 'RLS probe', 'open',"
                    "  now(), now())"
                    " RETURNING id"
                ),
                {"tid": tenant["id"]},
            ).one()
            db.session.commit()
            period_id = row[0]

    try:
        probe = _probe_tenant(app)

        with app.app_context():
            with use_tenant(_tenant_orm(probe)):
                leaks = db.session.execute(
                    text("SELECT id FROM accounting_periods" " WHERE id = :pid"),
                    {"pid": period_id},
                ).all()
            assert leaks == [], (
                f"period {period_id} leaked under probe GUC "
                f"({len(leaks)} rows); RLS policy did not filter"
            )

        with app.app_context():
            with use_tenant(_tenant_orm(tenant)):
                control = db.session.execute(
                    text("SELECT start_date, end_date FROM" " accounting_periods WHERE id = :pid"),
                    {"pid": period_id},
                ).all()
            assert len(control) == 1, (
                f"control read failed: period {period_id} not " f"visible under owner GUC"
            )
            assert control[0][0] == date(2099, 1, 1)
            assert control[0][1] == date(2099, 1, 31)
    finally:
        with app.app_context():
            with use_tenant(_tenant_orm(tenant)):
                db.session.execute(
                    text("DELETE FROM accounting_periods WHERE id = :pid"),
                    {"pid": period_id},
                )
                db.session.commit()
