"""Integration tests for FineService -> SMS enqueue wiring (Phase 7.4a).

Verifies that FineService.apply() enqueues a fine_applied SMS in the
same transaction as the fine, and that notification failures do not
block the domain operation.
"""

import datetime as dt
import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.services.fine_service import FineService
from app.tenants.notifications.models import SmsOutbox
from app.tenants.notifications.services.sms_service import SmsService


def _setup_meeting(app, tenant):
    """Create 3 members + positions, cycle, start cycle, start meeting."""
    from sqlalchemy import text as _text

    from app.tenants.group.models import GroupMeeting, GroupPosition
    from app.tenants.group.services.cycle_service import CycleService
    from app.tenants.group.services.meeting_service import MeetingService
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            # Test isolation: ux_group_cycles_one_active_per_tenant is a
            # partial unique index. A previous test in this session left
            # its cycle active; close it before starting a fresh one.
            db.session.execute(
                _text(
                    "UPDATE group_cycles SET status = 'closed' "
                    "WHERE tenant_id = :tid AND status = 'active'"
                ),
                {"tid": tid},
            )
            db.session.flush()

            branch = Branch.query.filter_by(tenant_id=tid).first()
            members = []
            for i in range(3):
                m = MemberService.create(
                    tenant_id=tid,
                    actor_id=None,
                    data={
                        "first_name": f"Fine{i}_{tag}",
                        "last_name": "Test",
                        "phone": f"07{tag[:6]}{i:02d}",
                        "date_of_birth": dt.date(1990, 1, 1),
                        "gender": "male",
                        "branch_id": branch.id,
                    },
                )
                members.append(m)

            cycle = CycleService.create(
                label=f"FineTest {tag}",
                start_date=dt.date(2026, 6, 1),
                end_date=dt.date(2026, 6, 22),
                share_price=Decimal("5000.00"),
                opening_cash=Decimal("0.00"),
                default_interest_rate=Decimal("0.10"),
            )
            for kind, m in (
                ("chair", members[0]),
                ("secretary", members[1]),
                ("treasurer", members[2]),
            ):
                db.session.add(
                    GroupPosition(
                        tenant_id=tid,
                        cycle_id=cycle.id,
                        position=kind,
                        member_id=m.id,
                        since_date=cycle.start_date,
                    )
                )
            db.session.flush()

            CycleService.start(cycle, user=None)
            db.session.flush()
            meeting = (
                GroupMeeting.query.filter_by(cycle_id=cycle.id)
                .order_by(GroupMeeting.meeting_number)
                .first()
            )
            MeetingService.start(meeting, user=None)
            db.session.commit()
            return {
                "cycle_id": cycle.id,
                "meeting_id": meeting.id,
                "member_id": members[0].id,
            }


def _catalog(app, tenant):
    """Create a fine catalog row. Returns the ID (committed)."""
    with app.app_context():
        with use_tenant(tenant):
            cat = FineService.create_catalog(
                code=f"late_{uuid.uuid4().hex[:6]}",
                name="Late arrival",
                amount=Decimal("500"),
                reason_type="late",
            )
            db.session.commit()
            return cat.id


def _force_close_cycle(app, tenant, cycle_id):
    """Close a test cycle so subsequent tests (in any file) can start
    fresh. Mirrors the helper in test_group_meeting_errors.py.

    ux_group_cycles_one_active_per_tenant is a partial unique index;
    an active cycle left over from a prior test fails any later test
    that calls CycleService.start() against the same tenant.
    """
    from app.tenants.group.classification import CycleStatus
    from app.tenants.group.models import GroupCycle

    try:
        with app.app_context():
            with use_tenant(tenant):
                c = db.session.get(GroupCycle, cycle_id)
                if c and c.status == CycleStatus.ACTIVE.value:
                    c.status = CycleStatus.CLOSED.value
                    db.session.commit()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _close_active_cycles_after_test(app, tenant):
    """Belt-and-suspenders: close any active cycle on this tenant after
    the test, regardless of whether the test's own finally ran.
    """
    yield
    from sqlalchemy import text as _text

    try:
        with app.app_context():
            with use_tenant(tenant):
                db.session.execute(
                    _text(
                        "UPDATE group_cycles SET status = 'closed' "
                        "WHERE tenant_id = :tid AND status = 'active'"
                    ),
                    {"tid": tenant["id"]},
                )
                db.session.commit()
    except Exception:
        pass


@pytest.fixture
def sms_enabled(app, tenant):
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                TenantFeatureFlag(
                    flag="sms_notifications",
                    enabled=True,
                )
            )
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).delete()
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_apply_enqueues_outbox_row_flag_off(app, tenant):
    """Default flag (off): enqueue still writes an outbox row, with
    status='feature_disabled'. Proves wiring works independent of the
    flag state.
    """
    setup = _setup_meeting(app, tenant)
    catalog_id = _catalog(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            g.pop("_feature_flags_cache", None)
            from app.tenants.group.models import GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_id"])
            from app.tenants.group.models import GroupFineCatalog

            cat = db.session.get(GroupFineCatalog, catalog_id)

            fine = FineService.apply(meeting, member, catalog=cat)
            db.session.commit()

            rows = SmsOutbox.query.filter_by(
                template_code="fine_applied",
            ).all()
            assert len(rows) == 1
            assert rows[0].recipient_member_id == member.id
            assert rows[0].status == "feature_disabled"
            assert rows[0].dedupe_key == f"fine_applied:{fine.id}"


def test_apply_enqueues_pending_when_flag_on(app, tenant, sms_enabled):
    setup = _setup_meeting(app, tenant)
    catalog_id = _catalog(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_id"])
            from app.tenants.group.models import GroupFineCatalog

            cat = db.session.get(GroupFineCatalog, catalog_id)

            FineService.apply(meeting, member, catalog=cat)
            db.session.commit()

            rows = SmsOutbox.query.filter_by(
                template_code="fine_applied",
            ).all()
            assert len(rows) == 1
            assert rows[0].status == "pending"


def test_apply_does_not_double_enqueue(app, tenant, sms_enabled):
    """Second apply on same (meeting, member, catalog) returns existing
    (idempotency in apply()) — no duplicate outbox row.
    """
    setup = _setup_meeting(app, tenant)
    catalog_id = _catalog(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_id"])
            from app.tenants.group.models import GroupFineCatalog

            cat = db.session.get(GroupFineCatalog, catalog_id)

            FineService.apply(meeting, member, catalog=cat)
            db.session.commit()
            FineService.apply(meeting, member, catalog=cat)
            db.session.commit()

            assert (
                SmsOutbox.query.filter_by(
                    template_code="fine_applied",
                ).count()
                == 1
            )


def test_apply_survives_sms_enqueue_failure(app, tenant, sms_enabled):
    """If enqueue raises, the fine is still applied and no exception
    propagates. Best-effort notification: domain operation wins.
    """
    setup = _setup_meeting(app, tenant)
    catalog_id = _catalog(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupFineApplied, GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_id"])
            from app.tenants.group.models import GroupFineCatalog

            cat = db.session.get(GroupFineCatalog, catalog_id)

            with patch.object(
                SmsService,
                "enqueue",
                side_effect=RuntimeError("boom"),
            ):
                fine = FineService.apply(meeting, member, catalog=cat)

            db.session.commit()

            assert fine.id is not None
            assert GroupFineApplied.query.filter_by(id=fine.id).count() == 1
            assert (
                SmsOutbox.query.filter_by(
                    template_code="fine_applied",
                ).count()
                == 0
            )


def test_apply_sms_context_matches_fine(app, tenant, sms_enabled):
    setup = _setup_meeting(app, tenant)
    catalog_id = _catalog(app, tenant)

    with app.app_context():
        with use_tenant(tenant):
            from app.tenants.group.models import GroupMeeting
            from app.tenants.members.models import Member

            meeting = db.session.get(GroupMeeting, setup["meeting_id"])
            member = db.session.get(Member, setup["member_id"])
            from app.tenants.group.models import GroupFineCatalog

            cat = db.session.get(GroupFineCatalog, catalog_id)

            _ = FineService.apply(meeting, member, catalog=cat)
            db.session.commit()

            row = SmsOutbox.query.filter_by(
                template_code="fine_applied",
            ).first()
            ctx = row.context_json
            assert ctx["first_name"] == member.first_name
            assert ctx["amount"] == "500.0"
            assert ctx["reason"] == "Late arrival"
            assert len(ctx["date"]) == 10  # YYYY-MM-DD
