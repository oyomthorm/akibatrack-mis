"""RLS guard for member_otp (Phase 8.1, ADR-0050 §2.1).

The table is new in migration 0050. `app.conftest.TENANT_TABLES` must
contain it so `_apply_rls()` creates the same policy the migration
applies; otherwise the test DB has no RLS on this table and the ORM
filter is the only line of defence (item 11 lesson).

Pattern mirrors tests/integration/test_rls_group_tables.py:
  - reuse a fixed-slug probe tenant (the central wipe does not cover
    `tenants`)
  - unique tag on inserted rows
  - raw-SQL read under a different tenant's GUC must see nothing

The `member_otp` row is created via the ORM (tests the model path).
The `Member` it hangs off is created via raw SQL because creating a
Member through the service layer requires many required fields and
does not test anything this file cares about.
"""

import datetime as dt
import uuid

from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db


def _probe_tenant(app):
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        slug = "rls-otp-probe"
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _ = ProvisioningService.create(
                slug=slug,
                name="RLS OTP Probe",
                edition="sacco",
                admin_email="rls-otp@probe.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


def _create_probe_member_and_otp(app, probe, tag):
    """Raw-insert a Member, then ORM-insert a MemberOtp hanging off it."""
    from app.tenants.identity.models import MemberOtp
    from app.tenants.organization.services.branch_service import (
        BranchService,
    )

    with app.app_context():
        with use_tenant(probe):
            # The autouse `_wipe_tenant_tables` wipes `branches` before
            # each test, but the probe tenant row itself persists (the
            # central wipe does not cover `tenants`). So we cannot rely
            # on ProvisioningService having seeded a branch — its
            # `ensure_default()` only runs on first-time creation.
            # Call it here: idempotent, cheap, and matches the pattern
            # in test_rls_group_tables.py (which creates a cycle every
            # run rather than relying on first-run seeding).
            BranchService.ensure_default()
            branch_id = db.session.execute(
                text("SELECT id FROM branches WHERE tenant_id = :tid LIMIT 1"),
                {"tid": probe["id"]},
            ).scalar()
            if branch_id is None:
                raise RuntimeError(
                    f"BranchService.ensure_default() ran but the probe "
                    f"tenant {probe['slug']} still has no branch"
                )

            member_id = db.session.execute(
                text(
                    "INSERT INTO members ("
                    "  tenant_id, member_no, first_name, last_name, "
                    "  phone_enc, phone_hash, date_of_birth, gender, "
                    "  branch_id, joined_at, status, created_at, updated_at"
                    ") VALUES ("
                    "  :tid, :mno, 'Probe', 'Member', "
                    "  decode('00', 'hex')::bytea, :phash, "
                    "  '1990-01-01'::date, 'F', "
                    "  :bid, now(), 'active', now(), now()"
                    ") RETURNING id"
                ),
                {
                    "tid": probe["id"],
                    "mno": f"PROBE-{tag}"[:15],
                    "phash": f"probe_{tag}"[:64],
                    "bid": branch_id,
                },
            ).scalar()

            otp = MemberOtp(
                member_id=member_id,
                code_hash="x" * 64,
                expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=10),
            )
            db.session.add(otp)
            db.session.commit()
            return member_id, otp.id


def test_member_otp_does_not_leak_across_tenants(app, tenant):
    """Raw-SQL read under tenant A's GUC must not see tenant B's OTP row."""
    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]
    _member_id, otp_id = _create_probe_member_and_otp(app, probe, tag)

    with app.app_context():
        with use_tenant(tenant):
            row = db.session.execute(
                text("SELECT id, tenant_id FROM member_otp WHERE id = :id"),
                {"id": otp_id},
            ).first()

    assert row is None, (
        f"LEAK: member_otp id={otp_id} (tenant_id={probe['id']}) is "
        f"visible from tenant {tenant['id']}'s context via raw SQL. "
        f"TENANT_TABLES is missing member_otp - item 11 regression."
    )


def test_member_otp_is_visible_to_its_own_tenant(app):
    """Guard: same raw read under the owning tenant's GUC works."""
    probe = _probe_tenant(app)
    tag = uuid.uuid4().hex[:8]
    _member_id, otp_id = _create_probe_member_and_otp(app, probe, tag)

    with app.app_context():
        with use_tenant(probe):
            row = db.session.execute(
                text("SELECT id, tenant_id FROM member_otp WHERE id = :id"),
                {"id": otp_id},
            ).first()

    assert row is not None, (
        f"own-tenant read failed for member_otp id={otp_id} "
        f"(tenant_id={probe['id']}) - the read path is broken; "
        f"investigate before trusting the leak test."
    )
