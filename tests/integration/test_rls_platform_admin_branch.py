"""Tests for the platform_admin RLS branch (Phase 7.4e).

Verifies:
  - Migration 0049 applied the branch to all 16 Phase 6/7 tables
  - Behavioral: platform_admin context allows cross-tenant reads
  - dispatch_due_sms scans cross-tenant in one call (no per-tenant loop)

Structural test note: this project's test DB is not a migrated DB -
`conftest.app` fixture does `create_all()` + `_apply_rls()`. _apply_rls
iterates `app.conftest.TENANT_TABLES`, so the test DB only has policies
for tables in that list. The 12 group_* tables were never added to
TENANT_TABLES (Phase 6 oversight; group tests currently rely on the ORM
TenantMixin filter, not DB RLS). So the structural test asserts only on
the Phase 7 tables that TENANT_TABLES actually covers - the 4 SMS
tables. Migration correctness for all 16 is verified separately against
the dev DB (see the verification script in the commit body / ADR-0049
R2).
"""

import datetime as dt
import uuid

import pytest
from flask import g
from sqlalchemy import text

from app.conftest import TENANT_TABLES, use_tenant
from app.extensions import db
from app.tasks.notification_tasks import dispatch_due_sms

_PHASE7_TABLES = (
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
    "sms_outbox",
    "sms_delivery_log",
    "notification_preferences",
    "sms_usage",
)


def _probe_tenant(app):
    """Second tenant for cross-tenant testing. Fixed slug -> reused."""
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        slug = "rls-probe"
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _ = ProvisioningService.create(
                slug=slug,
                name="RLS Probe",
                edition="group",
                admin_email="rls@probe.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


# ---------------------------------------------------------------------------
# Structural: pg_policies has platform_admin branch on test-DB-enabled tables
# ---------------------------------------------------------------------------


def test_phase7_tables_in_test_db_have_platform_admin_branch(app):
    """Tables in both _PHASE7_TABLES and TENANT_TABLES have a policy with
    the platform_admin branch.

    Scoped to TENANT_TABLES because the test DB uses _apply_rls() (which
    iterates TENANT_TABLES) rather than running migrations. Group tables
    aren't in TENANT_TABLES in this repo; see module docstring.
    """
    scoped = set(_PHASE7_TABLES) & set(TENANT_TABLES)
    if not scoped:
        pytest.skip("no Phase 7 tables in TENANT_TABLES")

    with app.app_context():
        rows = db.session.execute(
            text("""
            SELECT tablename, qual, with_check
            FROM pg_policies
            WHERE tablename = ANY(:tabs)
        """),
            {"tabs": list(scoped)},
        ).all()

        found = {r[0] for r in rows}
        missing = scoped - found
        assert not missing, (
            f"Missing policy on {sorted(missing)} " f"(in-scope tables: {sorted(scoped)})"
        )

        for tablename, qual, with_check in rows:
            assert (
                qual and "is_platform_admin" in qual
            ), f"{tablename}: qual missing is_platform_admin. {qual!r}"
            assert with_check and "is_platform_admin" in with_check, (
                f"{tablename}: with_check missing is_platform_admin. " f"{with_check!r}"
            )


# ---------------------------------------------------------------------------
# Behavioral: cross-tenant reads under platform_admin
# ---------------------------------------------------------------------------


def _seed_sms_outbox_row(tenant_id, dedupe_key):
    """Insert one pending SmsOutbox row directly (bypasses feature flag)."""
    from app.tenants.notifications.models import SmsOutbox

    row = SmsOutbox(
        tenant_id=tenant_id,
        phone_enc_snapshot=b"\xde\xad\xbe\xef" * 4,
        template_code="fine_applied",
        context_json={"i": 1},
        status="pending",
        scheduled_for=dt.datetime.utcnow(),
        dedupe_key=dedupe_key,
    )
    db.session.add(row)
    db.session.flush()
    return row.id


def test_platform_admin_sees_all_tenants(app, tenant):
    """Under platform_admin context, sms_outbox query is cross-tenant."""
    from app.core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
    )
    from app.tenants.notifications.models import SmsOutbox

    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]

    with app.app_context():
        set_platform_admin(True)
        try:
            _seed_sms_outbox_row(tenant["id"], f"pa:{tag}:acme")
            _seed_sms_outbox_row(probe["id"], f"pa:{tag}:probe")
            db.session.commit()
        finally:
            clear_platform_admin()

    with app.app_context():
        set_platform_admin(True)
        try:
            count = SmsOutbox.query.filter(SmsOutbox.dedupe_key.like(f"pa:{tag}:%")).count()
            assert count == 2, f"platform_admin should see 2 rows, got {count}"
        finally:
            clear_platform_admin()

    with app.app_context():
        with use_tenant(tenant):
            count = SmsOutbox.query.filter(SmsOutbox.dedupe_key.like(f"pa:{tag}:%")).count()
            assert count == 1, f"tenant user should see 1 row, got {count}"


# ---------------------------------------------------------------------------
# Behavioral: dispatch_due_sms scans cross-tenant
# ---------------------------------------------------------------------------


def test_dispatch_due_sms_scans_cross_tenant(app, tenant):
    """One dispatch call picks up pending rows for both tenants."""
    from app.core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
    )

    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]

    with app.app_context():
        set_platform_admin(True)
        try:
            row_acme = _seed_sms_outbox_row(
                tenant["id"],
                f"ct:{tag}:acme",
            )
            row_probe = _seed_sms_outbox_row(
                probe["id"],
                f"ct:{tag}:probe",
            )
            db.session.commit()
        finally:
            clear_platform_admin()

    dispatched = []
    with app.app_context():
        result = dispatch_due_sms(
            dispatcher=lambda id, **k: dispatched.append(id),
        )

    assert result["dispatched"] >= 2
    assert row_acme in dispatched
    assert row_probe in dispatched
