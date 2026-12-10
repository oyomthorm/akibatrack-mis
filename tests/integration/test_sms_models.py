"""Model-level tests for the four SMS delivery tables (Phase 7.1).

Covers: migration 0047 applied correctly, defaults fire, unique
constraints (both hard and partial), RLS policies installed and
enforced cross-tenant, and binary phone_enc_snapshot round-trip.

Cross-tenant RLS test creates a probe tenant once (fixed slug, reused
across runs). The probe's rows are cleaned by _WIPE_ORDER (extended
in this commit), so accumulation is bounded.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.conftest import use_tenant
from app.extensions import db


def _probe_tenant(app):
    """Return a second tenant for cross-tenant RLS testing.

    Uses a fixed slug so repeated runs reuse the same tenant row —
    no unbounded accumulation. The _WIPE_ORDER extension added in
    this commit clears the SMS rows between tests.
    """
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        slug = "rls-probe"
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _admin = ProvisioningService.create(
                slug=slug,
                name="RLS Probe",
                edition="group",
                admin_email="rls@probe.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


def _make_outbox(tenant_id, **overrides):
    from app.tenants.notifications.models import SmsOutbox

    data = dict(
        tenant_id=tenant_id,
        phone_enc_snapshot=b"\xde\xad\xbe\xef" * 8,
        template_code="test_event",
        context_json={"k": "v"},
        status="pending",
        scheduled_for=dt.datetime.utcnow(),
    )
    data.update(overrides)
    return SmsOutbox(**data)


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------


def test_outbox_defaults(app, tenant):
    from app.tenants.notifications.models import SmsOutbox

    with app.app_context():
        with use_tenant(tenant):
            row = _make_outbox(tenant["id"])
            db.session.add(row)
            db.session.commit()
            db.session.refresh(row)

            assert row.id is not None
            assert row.status == "pending"
            assert row.attempt_count == 0
            assert row.last_attempt_at is None
            assert row.last_error is None
            assert row.dedupe_key is None
            assert row.created_at is not None
            assert row.updated_at is not None


def test_usage_defaults(app, tenant):
    from app.tenants.notifications.models import SmsUsage

    with app.app_context():
        with use_tenant(tenant):
            row = SmsUsage(
                tenant_id=tenant["id"],
                period=dt.date(2026, 10, 1),
            )
            db.session.add(row)
            db.session.commit()
            db.session.refresh(row)

            assert row.sent_count == 0
            assert row.failed_count == 0
            assert row.cost_ugx == 0
            assert row.last_updated is not None


# ---------------------------------------------------------------------------
# Unique constraints
# ---------------------------------------------------------------------------


def test_usage_unique_tenant_period(app, tenant):
    from app.tenants.notifications.models import SmsUsage

    with app.app_context():
        with use_tenant(tenant):
            p = dt.date(2026, 10, 1)
            db.session.add(SmsUsage(tenant_id=tenant["id"], period=p))
            db.session.commit()

            db.session.add(SmsUsage(tenant_id=tenant["id"], period=p))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()


def test_notification_preference_unique_member_channel_event(app, tenant):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.notifications.models import NotificationPreference
    from app.tenants.organization.models import Branch

    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            tag = uuid.uuid4().hex[:8]
            member = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Pref",
                    "last_name": tag,
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            db.session.add(
                NotificationPreference(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    channel="sms",
                    event_code="meeting_reminder",
                    opted_in=False,
                )
            )
            db.session.commit()

            db.session.add(
                NotificationPreference(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    channel="sms",
                    event_code="meeting_reminder",
                    opted_in=True,
                )
            )
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()


def test_outbox_dedupe_key_unique_when_set(app, tenant):
    """Partial unique index: dedupe_key must be unique when non-NULL,
    but multiple NULL dedupe_keys are fine (that's the whole point of
    the WHERE dedupe_key IS NOT NULL clause).
    """
    with app.app_context():
        with use_tenant(tenant):
            db.session.add(_make_outbox(tenant["id"], dedupe_key="loan_approved:1"))
            db.session.commit()

            # Duplicate non-NULL dedupe_key -> IntegrityError
            db.session.add(_make_outbox(tenant["id"], dedupe_key="loan_approved:1"))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()

            # Multiple NULL dedupe_key -> allowed
            db.session.add(_make_outbox(tenant["id"], dedupe_key=None))
            db.session.add(_make_outbox(tenant["id"], dedupe_key=None))
            db.session.commit()


# ---------------------------------------------------------------------------
# RLS
# ---------------------------------------------------------------------------


def test_rls_policies_installed_on_all_four_tables(app):
    """Structural check: every table has a tenant_isolation policy.

    Reads pg_policies directly — this is the migration's RLS section
    verified against the DB catalog, not the source file.
    """
    with app.app_context():
        # Policy naming differs between migrations (tenant_isolation,
        # from 0044 onwards) and conftest._apply_rls ({table}_tenant_isolation,
        # from 0002 onwards). Both are semantically equivalent - match on
        # tablename only.
        rows = db.session.execute(
            text("""
            SELECT DISTINCT tablename
            FROM pg_policies
            WHERE tablename IN (
                'sms_outbox','sms_delivery_log',
                'notification_preferences','sms_usage'
            )
        """)
        ).all()

        tables_with_policy = {r[0] for r in rows}
        expected_tables = {
            "sms_outbox",
            "sms_delivery_log",
            "notification_preferences",
            "sms_usage",
        }
        assert tables_with_policy == expected_tables, (
            f"RLS missing on: {expected_tables - tables_with_policy}. "
            f"Got policies on: {tables_with_policy}"
        )


def test_rls_blocks_cross_tenant_read(app, tenant):
    """Behavioral check: rows written as tenant A are invisible to
    tenant B — even with the same query filter.
    """
    from app.tenants.notifications.models import SmsOutbox

    probe = _probe_tenant(app)

    with app.app_context():
        # Insert one row as acme
        with use_tenant(tenant):
            db.session.add(
                _make_outbox(
                    tenant["id"],
                    template_code="rls_cross_test",
                )
            )
            db.session.commit()

        # Query as probe tenant — should see 0 rows
        with use_tenant(probe):
            count = SmsOutbox.query.filter_by(
                template_code="rls_cross_test",
            ).count()
            assert count == 0, f"RLS leak: probe tenant sees {count} acme rows"


# ---------------------------------------------------------------------------
# Binary round-trip
# ---------------------------------------------------------------------------


def test_phone_enc_snapshot_round_trips(app, tenant):
    """LargeBinary preserves bytes exactly (this is the PII snapshot)."""
    from app.tenants.notifications.models import SmsOutbox

    payload = bytes(range(256)) * 4  # 1024 bytes, all byte values
    with app.app_context():
        with use_tenant(tenant):
            row = _make_outbox(
                tenant["id"],
                phone_enc_snapshot=payload,
            )
            db.session.add(row)
            db.session.commit()
            row_id = row.id

        db.session.expire_all()
        with use_tenant(tenant):
            fetched = db.session.get(SmsOutbox, row_id)
            assert fetched.phone_enc_snapshot == payload
