"""Tests for ConsistencyService (open item 8, tier 1+3).

The consistency checker is the verification gate for VSLA data integrity
and the "20 invariants" the resume doc names as load-bearing for future
migrations. Before this file, only `flask vsla-verify` exercised it, and
only in the demo-seeding workflow. No pytest test.

Coverage here:
1. Happy path: a freshly seeded VSLA passes verification (service + CLI).
3. Read-only guarantee: verify() does not insert or delete rows.

Tier 2 (mutation detection - corrupting data and asserting the specific
violation fires) is a separate commit, after the model field names for
mutation targets are confirmed. This file ships the invariant contract
that tier 2 will extend.

Fixture: provisions a fresh group tenant via ProvisioningService (uuid
slug, no cleanup - 'tenants' is not in the central wipe, matching the
pattern in test_tenant_provisioning.py and test_cli.py), then seeds via
`flask seed-demo-vsla` (same path demo-reset uses).

The verify() call needs BOTH platform_admin AND tenant context: it
queries Member (outside group RLS scope, requires platform_admin) and
group_* tables (require current_tenant). Mirror the context dance from
app/cli.py:vsla_verify exactly - do NOT use use_tenant() here because its
after_begin listener only re-applies current_tenant, not is_platform_admin.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_platform_admin,
    clear_tenant,
    set_platform_admin,
    set_tenant,
)
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)
from app.tenants.group.services.consistency_service import (
    ConsistencyService,
)

_GROUP_TABLES = (
    "group_cycles",
    "group_meetings",
    "group_attendance",
    "group_meeting_entries",
    "group_fines_catalog",
    "group_fines_applied",
    "group_positions",
    "group_loans",
    "group_loan_repayments",
    "group_shareout_runs",
    "group_shareout_payouts",
    "group_fund_transactions",
)


def _tag():
    return uuid.uuid4().hex[:8]


def _run_verify(app, tenant_id):
    """Run ConsistencyService.verify() with the same context vsla-verify uses.

    Mirrors app/cli.py:vsla_verify exactly:
      set_platform_admin(True) + SET LOCAL app.is_platform_admin
      set_tenant(t) + SET LOCAL app.current_tenant

    Both contexts are required - Member is outside group RLS scope.
    Uses explicit set/clear rather than use_tenant() because use_tenant's
    after_begin listener re-applies only current_tenant, not
    is_platform_admin, which would break verify() on any commit boundary.
    """
    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        assert t is not None, f"tenant id={tenant_id} not found"
        set_platform_admin(True)
        db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
        try:
            return ConsistencyService.verify(tenant_id)
        finally:
            clear_platform_admin()
            clear_tenant()


def _snapshot_counts(app):
    """Snapshot row counts for every group_* table, cross-tenant.

    platform_admin context makes all rows visible regardless of tenant,
    so any INSERT or DELETE during verify() shows up as a count change.
    UPDATE (which preserves counts) is out of scope for this read-only
    guard - happy-path assertions cover the semantic stability.
    """
    with app.app_context():
        set_platform_admin(True)
        db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
        try:
            counts = {}
            for name in _GROUP_TABLES:
                n = db.session.execute(text(f"SELECT COUNT(*) FROM {name}")).scalar()
                counts[name] = int(n)
            return counts
        finally:
            clear_platform_admin()


@pytest.fixture(scope="function")
def seeded_vsla(app, capsys):
    """Provision a fresh group tenant and seed via flask seed-demo-vsla.

    Function-scoped - NOT module-scoped - despite the ~5s seeding cost.
    The autouse `_wipe_tenant_tables` fixture runs `DELETE FROM members`
    between module-fixture setup and test body. `group_meeting_entries.
    member_id` has an ON DELETE CASCADE FK to `members`, so a module-
    scoped fixture's seeded entries are destroyed before the first test
    sees them. The wipe must run first, THEN the seed. Function scope
    forces that order (autouse function fixture runs before explicit
    function fixture). Tier 2 mutation tests also need per-test
    isolation, so this is the right scope even without the cascade bug.
    """
    tag = _tag()
    slug = f"consist-{tag}"
    email = f"admin@consist-{tag}.test"

    with app.app_context():
        tenant, _admin = ProvisioningService.create(
            slug=slug,
            name="Consistency Test VSLA",
            edition="group",
            admin_email=email,
            admin_password="strong-password-1",
        )
        tid = tenant.id

    from app.seeds.vsla import seed_demo_vsla

    try:
        with app.app_context():
            seed_demo_vsla(tenant=slug, members=20, seed=42)
    except SystemExit as exc:
        pytest.fail(f"seed-demo-vsla failed: exit={exc.code}")

    # Post-seed sanity: entries MUST exist immediately after seeding.
    # If 0, the seeder silently no-op'd entry creation, or the wipe
    # already ran (scope bug).
    from app.tenants.group.models import GroupMeetingEntry

    with app.app_context():
        n_entries = GroupMeetingEntry.query.filter_by(tenant_id=tid).count()
    captured = capsys.readouterr()
    assert n_entries > 0, (
        f"seeder exited 0 but created 0 entries for tenant {slug!r}.\n"
        f"Full output:\n{captured.out}"
    )

    yield {"id": tid, "slug": slug, "email": email}


# ---------------------------------------------------------------------------
# Tier 1: happy path
# ---------------------------------------------------------------------------


def test_freshly_seeded_vsla_passes_verification(app, seeded_vsla):
    """A freshly seeded VSLA satisfies all invariants."""
    report = _run_verify(app, seeded_vsla["id"])
    assert report.ok, "freshly seeded VSLA failed verification:\n" + "\n".join(report.to_lines())
    assert not report.errors, (
        f"expected 0 errors, got {len(report.errors)}: "
        f"{[(v.code, v.message) for v in report.errors]}"
    )


def test_vsla_verify_cli_exits_zero_on_clean_tenant(app, seeded_vsla):
    """flask vsla-verify exits 0 on a freshly seeded tenant."""
    runner = app.test_cli_runner()
    result = runner.invoke(args=["vsla-verify", f"--tenant={seeded_vsla['slug']}"])
    assert result.exit_code == 0, (
        f"vsla-verify failed: exit={result.exit_code}\n"
        f"output: {result.output!r}\n"
        f"exception: {result.exception!r}"
    )
    assert "PASS" in result.output, f"expected PASS in output, got: {result.output!r}"


# ---------------------------------------------------------------------------
# Tier 3: read-only guarantee
# ---------------------------------------------------------------------------


def test_verification_is_read_only(app, seeded_vsla):
    """verify() must not INSERT or DELETE rows on any group_* table."""
    before = _snapshot_counts(app)
    _run_verify(app, seeded_vsla["id"])
    after = _snapshot_counts(app)

    diff = {name: (before[name], after[name]) for name in before if before[name] != after[name]}
    assert not diff, f"verify() changed row counts: {diff} (table -> (before, after))"
