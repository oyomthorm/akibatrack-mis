"""Reproducer for open item 11: group_* tables not in TENANT_TABLES.

The test DB is built with `create_all()` + `_apply_rls()`, not the
migrations. `_apply_rls()` iterates `app.conftest.TENANT_TABLES` and
enables FORCE RLS + creates a policy on each listed table. The 12
group_* tables have real RLS in dev/prod (migrations 0044-0046) but
were never added to TENANT_TABLES, so the test DB has *no* RLS on them.
Group tests pass only because the ORM `TenantMixin` filter hides the
gap. See ADR-0049 R2 and docs/23_handoff.md open item 11.

This test proves the gap with a raw-SQL read, deliberately bypassing
the ORM filter:
  - a cycle row is created under a probe tenant (via CycleService)
  - a raw `SELECT` is issued under a *different* tenant's GUC
  - the row must be invisible

Today (no policy) the row is visible -> REPRODUCER (test fails).
After adding the 12 tables to TENANT_TABLES, the test passes.

A second, paired test reads the same row under its *own* tenant's GUC.
That guard passes before and after the fix; it ensures a "leak" signal
is never caused by a broken read path.

Fixture pattern mirrors tests/integration/test_rls_platform_admin_branch.py:
  - fixed-slug probe tenant (the central wipe does not cover `tenants`)
  - unique tag on inserted rows (group_* are not wiped either)
  - CycleService.create() so the row matches production
"""

import datetime as dt
import uuid

from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.services.cycle_service import CycleService


def _probe_tenant(app):
    """Second tenant for cross-tenant testing. Fixed slug -> reused."""
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        slug = "rls-group-probe"
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _ = ProvisioningService.create(
                slug=slug,
                name="RLS Group Probe",
                edition="group",
                admin_email="rls-group@probe.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


def _create_probe_cycle(app, probe, tag):
    with app.app_context():
        with use_tenant(probe):
            cycle = CycleService.create(
                label=f"rls-probe-{tag}",
                start_date=dt.date(2026, 1, 1),
                end_date=dt.date(2026, 1, 29),
            )
            db.session.flush()
            cycle_id = cycle.id
            db.session.commit()
    return cycle_id


def test_group_cycles_do_not_leak_across_tenants_via_raw_sql(app, tenant):
    """Raw-SQL read under tenant A's GUC must not see tenant B's cycle.

    Without an RLS policy the row is visible -> reproducer for item 11.
    With the policy (after fix) the row is invisible.
    """
    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]
    probe_cycle_id = _create_probe_cycle(app, probe, tag)

    with app.app_context():
        with use_tenant(tenant):
            row = db.session.execute(
                text("SELECT id, tenant_id, label " "FROM group_cycles WHERE id = :id"),
                {"id": probe_cycle_id},
            ).first()

    assert row is None, (
        f"LEAK: group_cycles id={probe_cycle_id} "
        f"(tenant_id={probe['id']}, label=rls-probe-{tag}) is visible "
        f"from tenant {tenant['id']}'s context via raw SQL. "
        f"TENANT_TABLES is missing group_* - open item 11 reproducer."
    )


def test_group_cycles_are_visible_to_their_own_tenant_via_raw_sql(app):
    """Guard: the same raw read under the owning tenant's GUC works.

    Ensures the leak test cannot pass because the row was never created
    or because the raw SQL is broken.
    """
    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]
    probe_cycle_id = _create_probe_cycle(app, probe, tag)

    with app.app_context():
        with use_tenant(probe):
            row = db.session.execute(
                text("SELECT id, tenant_id FROM group_cycles WHERE id = :id"),
                {"id": probe_cycle_id},
            ).first()

    assert row is not None, (
        f"own-tenant read failed for group_cycles id={probe_cycle_id} "
        f"(tenant_id={probe['id']}) - the reproducer's read path is "
        f"broken; investigate before trusting the leak test."
    )
