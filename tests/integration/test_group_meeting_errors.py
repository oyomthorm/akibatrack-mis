"""HTTP tests for meeting save/close error surfacing and Decimal guards.

Companion to the bbb9a12 fix + the per-field restructure. Covers four
paths:
- save + bad attendance status -> warning flash, entry still committed
- save + bad Decimal -> per-field warning, other fields untouched
- close + bad attendance -> rollback, meeting stays active
- close + bad Decimal -> rollback, meeting stays active

Setup uses the acme tenant (edition is a column, RLS is by tenant_id
- same approach as test_group_full_cycle.py). A group_secretary user
is created per test because seed_user defaults to 'manager' role
(which lacks group.meeting.conduct). group_secretary has both
conduct and close explicitly via _PHASE6_GROUP_PERMISSIONS; chair's
conduct access depends on the Phase-0 wildcard (still under resume
doc §2).

Each test uses a unique tag on cycle label + member phone + username
so runs in the same pytest session don't collide. The central wipe
does not cover group_* tables (resume doc §5 discovery), so test data
accumulates across tests in one session. Cycles are force-closed in
finally so the ux_group_cycles_one_active_per_tenant partial index
stays satisfiable for the next test.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db


def _tag():
    return uuid.uuid4().hex[:8]


def _group_user(app, tenant, role_name="group_secretary"):
    """Create a group_* user on acme. Returns plain dict."""
    from sqlalchemy import text as _t

    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    username = f"grp_{_tag()}"
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(_t(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        assert role is not None, f"role {role_name!r} not seeded"
        u = User(
            tenant_id=tenant["id"],
            username=username,
            email=f"{username}@acme.ug",
            role_id=role.id,
            active=True,
        )
        u.set_password("strong-password-1")
        db.session.add(u)
        db.session.commit()
        return {"id": u.id, "username": u.username, "password": "strong-password-1"}


def _member(tid, first_name, phone):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    branch = Branch.query.filter_by(tenant_id=tid).first()
    if branch is None:
        branch = Branch(tenant_id=tid, code="HQ", name="Head Office", active=True)
        db.session.add(branch)
        db.session.flush()
    return MemberService.create(
        tenant_id=tid,
        actor_id=None,
        data={
            "first_name": first_name,
            "last_name": "Probe",
            "phone": phone,
            "date_of_birth": dt.date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch.id,
        },
    )


def _setup(app, tenant):
    """Create 3 members + positions, start cycle + first meeting.

    CycleService.start requires chair/secretary/treasurer filled. The
    third member exists only to fill the treasurer slot - tests post
    bad data on members[0] and members[1] (returned as member_ids).
    Members[2] gets no attendance/entry form fields, so the loop in
    _persist_meeting_inputs skips it and the entry is created with
    all defaults.
    """
    from app.tenants.group.models import GroupMeeting, GroupPosition
    from app.tenants.group.services.cycle_service import CycleService
    from app.tenants.group.services.meeting_service import MeetingService

    tid = tenant["id"]
    tag = _tag()
    with app.app_context():
        with use_tenant(tenant):
            members = [_member(tid, f"Err{i}_{tag}", f"07{tag[:6]}{i:02d}") for i in range(3)]
            cycle = CycleService.create(
                label=f"ErrTest {tag}",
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
                "member_ids": [members[0].id, members[1].id],
            }


def _login(app, tenant, user):
    app.config["WTF_CSRF_ENABLED"] = False
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={"username": user["username"], "password": user["password"]},
        headers={"Host": host},
    )
    assert resp.status_code in (
        302,
        303,
    ), f"login failed: {resp.status_code} {resp.headers.get('Location')!r}"
    return client, host


def _post(client, host, url, data):
    return client.post(url, data=data, headers={"Host": host}, follow_redirects=True)


def _force_close_cycle(app, tenant, cycle_id):
    """Test cleanup: flip cycle status to closed via direct mutation.

    Bypasses CycleService.close (which enforces all meetings closed +
    shareout computed) because this is test cleanup, not a real close.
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


def test_save_surfaces_bad_attendance(app, tenant):
    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/save",
            {
                f"attendance_{m1}": "bogus_status",
                f"attendance_{m2}": "present",
            },
        )
        assert resp.status_code == 200
        assert b"invalid attendance" in resp.data, resp.data[:400]
        assert b"Meeting inputs saved with warnings" in resp.data
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])


def test_save_surfaces_bad_decimal_per_field(app, tenant):
    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/save",
            {
                f"attendance_{m1}": "present",
                f"attendance_{m2}": "present",
                f"savings_{m1}": "abc",
                f"savings_{m2}": "1000.00",
            },
        )
        assert resp.status_code == 200
        assert b"savings_amount invalid" in resp.data, resp.data[:400]
        assert b"Meeting inputs saved with warnings" in resp.data
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])


def test_close_rejects_on_bad_attendance(app, tenant):
    from app.tenants.group.classification import MeetingStatus
    from app.tenants.group.models import GroupMeeting

    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/close",
            {
                "physical": "1.00",
                f"attendance_{m1}": "bogus_status",
                f"attendance_{m2}": "present",
            },
        )
        assert resp.status_code == 200
        assert b"invalid attendance" in resp.data, resp.data[:400]
        assert b"Fix the errors above before closing" in resp.data
        with app.app_context():
            with use_tenant(tenant):
                m = db.session.get(GroupMeeting, setup["meeting_id"])
                assert m.status == MeetingStatus.ACTIVE.value
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])


def test_close_rejects_on_bad_decimal(app, tenant):
    from app.tenants.group.classification import MeetingStatus
    from app.tenants.group.models import GroupMeeting

    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/close",
            {
                "physical": "1.00",
                f"attendance_{m1}": "present",
                f"attendance_{m2}": "present",
                f"savings_{m1}": "abc",
            },
        )
        assert resp.status_code == 200
        assert b"savings_amount invalid" in resp.data, resp.data[:400]
        assert b"Fix the errors above before closing" in resp.data
        with app.app_context():
            with use_tenant(tenant):
                m = db.session.get(GroupMeeting, setup["meeting_id"])
                assert m.status == MeetingStatus.ACTIVE.value
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])


def test_close_succeeds_with_zero_physical(app, tenant):
    """Reproducer for open item 9: DataRequired rejects Decimal("0.00").

    A VSLA with zero cash (fresh cycle, or after full disbursement) is
    a legitimate state. DecimalField(validators=[DataRequired()]) treats
    Decimal("0.00") as falsy and rejects the form, blocking the close.
    Expected: close succeeds, flash 'Meeting closed.', meeting CLOSED.
    """
    from app.tenants.group.classification import MeetingStatus
    from app.tenants.group.models import GroupMeeting

    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/close",
            {
                "physical": "0.00",
                f"attendance_{m1}": "present",
                f"attendance_{m2}": "present",
            },
        )
        assert b"Physical cash count is required." not in resp.data, (
            f"BUG (item 9): zero-cash close rejected by DataRequired. " f"Body: {resp.data[:600]!r}"
        )
        assert b"Meeting closed." in resp.data, f"Expected success flash, got: {resp.data[:600]!r}"
        with app.app_context():
            with use_tenant(tenant):
                m = db.session.get(GroupMeeting, setup["meeting_id"])
                assert m.status == MeetingStatus.CLOSED.value
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])


def test_close_rejects_when_physical_is_empty(app, tenant):
    """Guard against over-correction when fixing item 9.

    If someone 'fixes' the zero bug with Optional() (which accepts
    empty as None), the meeting could close with physical=None and
    break the service. This test ensures empty still rejects with the
    required message.
    """
    from app.tenants.group.classification import MeetingStatus
    from app.tenants.group.models import GroupMeeting

    setup = _setup(app, tenant)
    user = _group_user(app, tenant)
    client, host = _login(app, tenant, user)
    try:
        m1, m2 = setup["member_ids"]
        resp = _post(
            client,
            host,
            f"/group/meetings/{setup['meeting_id']}/close",
            {
                "physical": "",
                f"attendance_{m1}": "present",
                f"attendance_{m2}": "present",
            },
        )
        assert b"Physical cash count is required." in resp.data
        with app.app_context():
            with use_tenant(tenant):
                m = db.session.get(GroupMeeting, setup["meeting_id"])
                assert m.status == MeetingStatus.ACTIVE.value
    finally:
        _force_close_cycle(app, tenant, setup["cycle_id"])
