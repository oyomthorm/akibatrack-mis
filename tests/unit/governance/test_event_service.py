"""Layer 2 tests: derived_events() from audit_log (ADR-0057 D15).

Seeds GovernanceMember rows + emits synthetic audit events directly
(via emit_audit_event) so the classification and filter logic is
tested in isolation from the appoint/remove/expire producers (which
are tested in test_governance_service.py and test_governance_tasks.py).
"""

import datetime as dt

from sqlalchemy import text

from app.core.security.audit import emit_audit_event
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.governance.models import GovernanceMember
from app.tenants.governance.services.event_service import (
    Event,
    derived_events,
)


def _seed_member(app, tenant, *, body_code="BOARD", person_user_id=1):
    """Create one GovernanceMember, return its id."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code=body_code,
                position_code="MEMBER",
                person_user_id=person_user_id,
                term_start=dt.date(2020, 1, 1),
                term_end=dt.date(2024, 12, 31),
                status="ACTIVE",
                appointment_source="ELECTED",
            )
            db.session.add(row)
            db.session.commit()
            return row.id
        finally:
            clear_tenant()


def _emit(app, tenant, *, member_id, action, new_value, old_value=None, actor_user_id=None):
    """Emit a synthetic governance_member audit row."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            emit_audit_event(
                action=action,
                entity="governance_member",
                entity_id=member_id,
                old_value=old_value,
                new_value=new_value,
                actor_user_id=actor_user_id,
            )
            db.session.commit()
        finally:
            clear_tenant()


def _read_events(app, tenant, *, body_code=None, as_of=None):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            return derived_events(
                tenant_id=tenant["id"],
                body_code=body_code,
                as_of=as_of,
            )
        finally:
            clear_tenant()


def _appoint_event(bc="BOARD"):
    return {
        "body_code": bc,
        "position_code": "MEMBER",
        "person_user_id": 1,
        "status": "ACTIVE",
        "term_start": "2020-01-01",
        "term_end": "2024-12-31",
        "appointment_source": "ELECTED",
    }


def test_derived_events_appoint(app, tenant):
    member_id = _seed_member(app, tenant, body_code="BOARD")
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="create",
        new_value=_appoint_event(),
        actor_user_id=42,
    )
    events = _read_events(app, tenant)
    assert len(events) == 1
    e = events[0]
    assert isinstance(e, Event)
    assert e.event_type == "governance.appointed"
    assert e.actor_user_id == 42
    assert e.entity_id == member_id
    assert e.body_code == "BOARD"
    assert e.position_code == "MEMBER"
    assert e.person_user_id == 1
    assert e.detail["appointment_source"] == "ELECTED"


def test_derived_events_remove(app, tenant):
    member_id = _seed_member(app, tenant)
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="create",
        new_value=_appoint_event(),
        actor_user_id=42,
    )
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="update",
        old_value={"status": "ACTIVE"},
        new_value={
            "status": "REMOVED",
            "removed_reason": "resignation",
            "removed_at": "2026-06-15T10:00:00+00:00",
        },
        actor_user_id=42,
    )
    events = _read_events(app, tenant)
    assert len(events) == 2
    assert [e.event_type for e in events] == [
        "governance.appointed",
        "governance.removed",
    ]
    assert events[1].detail["removed_reason"] == "resignation"


def test_derived_events_expire(app, tenant):
    member_id = _seed_member(app, tenant)
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="create",
        new_value=_appoint_event(),
        actor_user_id=42,
    )
    # expire events have actor_user_id=None (system event per D15)
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="update",
        old_value={"status": "ACTIVE"},
        new_value={
            "status": "EXPIRED",
            "expired_at": "2026-01-15T22:00:00+00:00",
            "as_of": "2026-01-15",
        },
        actor_user_id=None,
    )
    events = _read_events(app, tenant)
    assert len(events) == 2
    assert [e.event_type for e in events] == [
        "governance.appointed",
        "governance.expired",
    ]
    assert events[1].actor_user_id is None
    assert events[1].detail["as_of"] == "2026-01-15"


def test_derived_events_body_code_filter(app, tenant):
    m_board = _seed_member(app, tenant, body_code="BOARD", person_user_id=1)
    m_sup = _seed_member(app, tenant, body_code="SUPERVISORY", person_user_id=1)
    _emit(
        app,
        tenant,
        member_id=m_board,
        action="create",
        new_value=_appoint_event("BOARD"),
        actor_user_id=42,
    )
    _emit(
        app,
        tenant,
        member_id=m_sup,
        action="create",
        new_value=_appoint_event("SUPERVISORY"),
        actor_user_id=42,
    )
    all_events = _read_events(app, tenant)
    assert len(all_events) == 2
    board_events = _read_events(app, tenant, body_code="BOARD")
    assert len(board_events) == 1
    assert board_events[0].body_code == "BOARD"
    assert board_events[0].entity_id == m_board
    sup_events = _read_events(app, tenant, body_code="SUPERVISORY")
    assert len(sup_events) == 1
    assert sup_events[0].entity_id == m_sup


def test_derived_events_as_of_cutoff(app, tenant):
    member_id = _seed_member(app, tenant)
    _emit(
        app,
        tenant,
        member_id=member_id,
        action="create",
        new_value=_appoint_event(),
        actor_user_id=42,
    )
    # Pin audit row's created_at so the as_of day boundaries are
    # deterministic regardless of when the test runs.
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            db.session.execute(
                text(
                    "UPDATE audit_log SET created_at = :ts "
                    "WHERE entity = 'governance_member' AND entity_id = :eid"
                ),
                {
                    "ts": dt.datetime(2026, 1, 15, 12, 0),
                    "eid": member_id,
                },
            )
            db.session.commit()
        finally:
            clear_tenant()

    before = _read_events(app, tenant, as_of=dt.date(2026, 1, 14))
    assert before == []
    on_day = _read_events(app, tenant, as_of=dt.date(2026, 1, 15))
    assert len(on_day) == 1
    after = _read_events(app, tenant, as_of=dt.date(2026, 1, 16))
    assert len(after) == 1
