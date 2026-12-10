"""Service-layer tests for governance_service (Phase 10.3a Session 1).

Integration-flavored despite tests/unit/ location -- the service touches
the DB. Follows the codebase pattern where tests/unit/ holds service-logic
tests that need DB and tests/integration/ holds full request-response tests.
"""

import datetime as dt

import pytest

from app.core.tenancy.context import set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.governance.models import (
    BodyCatalogue,
    GovernanceMember,
    PositionCatalogue,
)
from app.tenants.governance.services import governance_service as gs


def _seed_catalogues(tenant_id):
    """Seed a minimal catalogue set for testing.

    Idempotent: skips codes that already exist for this tenant. Provisioning
    may seed default catalogues; the first test in this file runs after a
    tenant fixture that provisions such rows, and a plain add() would raise
    PK violation on body_catalogue_pkey. Wipe-only-between-tests does not
    help the first test, so we make this helper tolerant.
    """
    existing_bodies = {
        r[0] for r in db.session.query(BodyCatalogue.code).filter_by(tenant_id=tenant_id).all()
    }
    existing_positions = {
        r[0] for r in db.session.query(PositionCatalogue.code).filter_by(tenant_id=tenant_id).all()
    }
    for code, disp in (
        ("BOARD", "Board"),
        ("SUPERVISORY", "Supervisory"),
        ("VETTING", "Vetting"),
    ):
        if code in existing_bodies:
            continue
        db.session.add(
            BodyCatalogue(
                tenant_id=tenant_id,
                code=code,
                display_name=disp,
                min_size=3,
                max_size=9,
                quorum_size=2,
                term_years=3,
                requires_tenant_config=False,
                jurisdiction="UG",
            )
        )
    for code, disp, officer in (
        ("CHAIR", "Chairperson", True),
        ("TREASURER", "Treasurer", True),
        ("MEMBER", "Ordinary Member", False),
    ):
        if code in existing_positions:
            continue
        db.session.add(
            PositionCatalogue(
                tenant_id=tenant_id,
                code=code,
                display_name=disp,
                requires_board_membership=officer,
                is_officer=officer,
                is_standard=True,
            )
        )
    db.session.flush()


def _activate(tenant):
    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def test_validate_appointment_accepts_valid_tuple(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        gs.validate_appointment(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="CHAIR",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
        )


def test_validate_appointment_rejects_unknown_body(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        with pytest.raises(gs.GovernanceError, match="body_code"):
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="NOPE",
                position_code="CHAIR",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
            )


def test_validate_appointment_rejects_unknown_position(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        with pytest.raises(gs.GovernanceError, match="position_code"):
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="BOARD",
                position_code="NOPE",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
            )


def test_validate_appointment_rejects_non_sacco_entity_type(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        with pytest.raises(gs.GovernanceError, match="entity_type"):
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="BOARD",
                position_code="CHAIR",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
                entity_type="GROUP",
            )


def test_validate_appointment_rejects_cross_tenant_user(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        with pytest.raises(gs.GovernanceError, match="cross-tenant"):
            gs.validate_appointment(
                tenant_id=tenant["id"] + 99999,
                body_code="BOARD",
                position_code="CHAIR",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
            )


def test_sod_board_supervisory_blocked_in_full_mode(app, tenant, seed_user, monkeypatch):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        monkeypatch.setattr(gs, "_operating_mode", lambda _t: "FULL")
        db.session.add(
            GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code="SUPERVISORY",
                position_code="MEMBER",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
                appointment_source="ELECTED",
            )
        )
        db.session.flush()
        with pytest.raises(gs.SegregationViolation) as exc:
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="BOARD",
                position_code="MEMBER",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 2, 1),
            )
        assert exc.value.rule == "board_supervisory"


def test_sod_chair_treasurer_blocked_in_full_mode(app, tenant, seed_user, monkeypatch):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        monkeypatch.setattr(gs, "_operating_mode", lambda _t: "FULL")
        db.session.add(
            GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code="BOARD",
                position_code="TREASURER",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
                appointment_source="ELECTED",
            )
        )
        db.session.flush()
        with pytest.raises(gs.SegregationViolation) as exc:
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="BOARD",
                position_code="CHAIR",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 2, 1),
            )
        assert exc.value.rule == "chair_treasurer"


def test_sod_treasurer_teller_blocked_in_full_mode(app, tenant, seed_user, monkeypatch):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        monkeypatch.setattr(gs, "_operating_mode", lambda _t: "FULL")
        monkeypatch.setattr(gs, "_role_name_for_user", lambda _uid: "teller")
        with pytest.raises(gs.SegregationViolation) as exc:
            gs.validate_appointment(
                tenant_id=tenant["id"],
                body_code="BOARD",
                position_code="TREASURER",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
            )
        assert exc.value.rule == "treasurer_teller"


def test_sod_rules_skipped_in_limited_mode(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        # Default _operating_mode returns LIMITED; no monkeypatch.
        db.session.add(
            GovernanceMember(
                tenant_id=tenant["id"],
                entity_type="SACCO",
                entity_id=tenant["id"],
                body_code="SUPERVISORY",
                position_code="MEMBER",
                person_user_id=seed_user["id"],
                term_start=dt.date(2026, 1, 1),
                appointment_source="ELECTED",
            )
        )
        db.session.flush()
        gs.validate_appointment(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="MEMBER",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 2, 1),
        )


def test_appoint_creates_active_row(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        row = gs.appoint(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="CHAIR",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
        )
        db.session.flush()
        assert row.id is not None
        assert row.status == "ACTIVE"
        assert row.entity_type == "SACCO"
        assert row.entity_id == tenant["id"]
        assert row.term_start == dt.date(2026, 1, 1)


def test_remove_sets_status_and_reason(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        row = gs.appoint(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="MEMBER",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
        )
        db.session.flush()
        row_id = row.id
        gs.remove(member_id=row_id, removed_reason="resignation")
        db.session.flush()
        db.session.refresh(row)
        assert row.status == "REMOVED"
        assert row.removed_reason == "resignation"
        assert row.removed_at is not None


def test_remove_rejects_non_active(app, tenant, seed_user):
    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        row = gs.appoint(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="MEMBER",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
        )
        db.session.flush()
        gs.remove(member_id=row.id, removed_reason="resignation")
        db.session.flush()
        with pytest.raises(gs.GovernanceError, match="cannot remove"):
            gs.remove(member_id=row.id, removed_reason="resignation")


def test_appoint_writes_audit_event(app, tenant, seed_user):
    """[52] Layer 1: appoint() emits governance.appointed audit event."""
    from app.tenants.audit.models import AuditLog

    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        row = gs.appoint(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="CHAIR",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
            actor_id=seed_user["id"],
        )
        db.session.flush()
        audit = AuditLog.query.filter_by(
            tenant_id=tenant["id"],
            entity="governance_member",
            entity_id=row.id,
            action="create",
        ).all()
        assert len(audit) == 1, f"expected 1 create audit row, got {len(audit)}"
        assert audit[0].user_id == seed_user["id"]
        assert audit[0].new_value is not None
        assert "BOARD" in audit[0].new_value
        assert "ACTIVE" in audit[0].new_value


def test_remove_writes_audit_event(app, tenant, seed_user):
    """[52] Layer 1: remove() emits governance.removed audit event."""
    from app.tenants.audit.models import AuditLog

    with app.app_context():
        _activate(tenant)
        _seed_catalogues(tenant["id"])
        row = gs.appoint(
            tenant_id=tenant["id"],
            body_code="BOARD",
            position_code="CHAIR",
            person_user_id=seed_user["id"],
            term_start=dt.date(2026, 1, 1),
            actor_id=seed_user["id"],
        )
        db.session.flush()
        row_id = row.id
        gs.remove(
            member_id=row_id,
            removed_reason="resignation",
            actor_id=seed_user["id"],
        )
        db.session.flush()
        creates = AuditLog.query.filter_by(
            tenant_id=tenant["id"],
            entity="governance_member",
            entity_id=row_id,
            action="create",
        ).count()
        updates = AuditLog.query.filter_by(
            tenant_id=tenant["id"],
            entity="governance_member",
            entity_id=row_id,
            action="update",
        ).all()
        assert creates == 1
        assert len(updates) == 1, f"expected 1 update audit row, got {len(updates)}"
        assert updates[0].user_id == seed_user["id"]
        assert "REMOVED" in (updates[0].new_value or "")
        assert "resignation" in (updates[0].new_value or "")
