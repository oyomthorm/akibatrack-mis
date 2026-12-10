"""Governance service (ADR-0057 D5, D8, Phase 10.3a).

Module-level functions, following codebase convention (collateral_service,
guarantor_service). No classmethod wrapper.

Owns:
  - Appointment validation: catalogue lookup, cross-tenant user check,
    D5 structural SoD rules (gated by operating mode).
  - Mutations: appoint(), remove().
  - Operating-mode stub: returns LIMITED unconditionally in v1.
    Phase 10.3b (ADR-0058) replaces this with a real lookup.

Does NOT commit. Caller commits.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import text

from ....extensions import db
from ....platform.tenants.models import Tenant
from ...identity.models import User
from ..models import BodyCatalogue, GovernanceMember, PositionCatalogue


class GovernanceError(Exception):
    """Domain error from governance-service validation."""


class SegregationViolation(GovernanceError):
    """A D5 structural rule was violated.

    `rule` carries the machine name of the violation
    (board_supervisory / chair_treasurer / treasurer_teller).
    """

    def __init__(self, message: str, *, rule: str) -> None:
        super().__init__(message)
        self.rule = rule


def _operating_mode(tenant: Tenant) -> str:
    """Return the tenant's operating mode (ADR-0057 D5 R1).

    Delegates to ``app.core.security.sod.current_sod_mode``
    (ADR-0058 D2). Defaults to LIMITED when ``TenantConfig.settings``
    has no ``sod_operating_mode`` key -- which is the ADR-0058 D2
    default for new SACCO tenants.

    Tests may still monkeypatch this function to force a specific
    mode for enforcement-path coverage without touching the DB.
    """
    from ....core.security.sod import current_sod_mode

    return current_sod_mode(tenant.id)


def _load_user_for_governance(tenant_id: int, person_user_id: int) -> User:
    """Fetch person_user and reject cross-tenant mismatch.

    Users may legitimately have NULL tenant_id (platform admins); those
    cannot serve on any tenant's board. RLS protects reads but does not
    protect FK-write integrity: without this check a caller could
    attach a governance row for tenant A to a user belonging to
    tenant B.
    """
    user = db.session.get(User, person_user_id)
    if user is None:
        raise GovernanceError(f"person_user_id {person_user_id} not found")
    if user.tenant_id is None:
        raise GovernanceError(
            f"user {person_user_id} has no tenant_id (platform admin); "
            f"cannot be appointed to a tenant governance body"
        )
    if user.tenant_id != tenant_id:
        raise GovernanceError(
            f"cross-tenant appointment: user {person_user_id} belongs "
            f"to tenant {user.tenant_id}, not {tenant_id}"
        )
    return user


def validate_appointment(
    *,
    tenant_id: int,
    body_code: str,
    position_code: str,
    person_user_id: int,
    term_start: dt.date,
    entity_type: str = "SACCO",
    entity_id: int | None = None,
) -> None:
    """Validate a proposed appointment. Raises GovernanceError or
    SegregationViolation on failure. Returns None on success.

    Checks, in order:
      1. entity_type is 'SACCO' (D2 v1 semantics)
      2. entity_id == tenant_id (one SACCO per tenant in v1)
      3. body_code exists in tenant's body_catalogue
      4. position_code exists in tenant's position_catalogue
      5. person_user exists, has non-null tenant_id, tenant_id matches
      6. D5 structural SoD rules, in FULL mode only
    """
    if entity_type != "SACCO":
        raise GovernanceError(
            f"entity_type must be 'SACCO' in v1 (got {entity_type!r}); "
            f"GROUP and MONEYLENDER are reserved for future editions"
        )
    if entity_id is None:
        entity_id = tenant_id
    if entity_id != tenant_id:
        raise GovernanceError(
            f"entity_id must equal tenant_id in v1 (SACCO: one entity "
            f"per tenant; got entity_id={entity_id}, tenant_id={tenant_id})"
        )

    _load_user_for_governance(tenant_id, person_user_id)

    body = db.session.query(BodyCatalogue).filter_by(tenant_id=tenant_id, code=body_code).first()
    if body is None:
        raise GovernanceError(
            f"body_code {body_code!r} not in body_catalogue for " f"tenant {tenant_id}"
        )
    position = (
        db.session.query(PositionCatalogue)
        .filter_by(tenant_id=tenant_id, code=position_code)
        .first()
    )
    if position is None:
        raise GovernanceError(
            f"position_code {position_code!r} not in position_catalogue " f"for tenant {tenant_id}"
        )

    tenant = db.session.get(Tenant, tenant_id)
    _check_sod(
        tenant=tenant,
        tenant_id=tenant_id,
        body_code=body_code,
        position_code=position_code,
        person_user_id=person_user_id,
    )


def _role_name_for_user(person_user_id: int) -> str | None:
    """Look up role name for a user via roles table.

    roles has no RLS (migration 0005, ADR-0011) — safe cross-tenant query.
    Returns None if user has no role.
    """
    return db.session.execute(
        text("SELECT r.name FROM roles r " "JOIN users u ON u.role_id = r.id " "WHERE u.id = :uid"),
        {"uid": person_user_id},
    ).scalar()


def _check_sod(
    *,
    tenant: Tenant,
    tenant_id: int,
    body_code: str,
    position_code: str,
    person_user_id: int,
) -> None:
    """Enforce D5 structural segregation rules in FULL mode.

    No-op in LIMITED mode (default for v1). Rules:
      1. Board != Supervisory
      2. Chair != Treasurer
      3. Treasurer != teller
      4. Vetting != candidate — deferred (ADR-0057 R3 reword; no
         candidate concept in v1). No-op.
    """
    if _operating_mode(tenant) != "FULL":
        return

    active_rows = (
        db.session.query(GovernanceMember)
        .filter_by(
            tenant_id=tenant_id,
            person_user_id=person_user_id,
            status="ACTIVE",
        )
        .all()
    )
    active_bodies = {r.body_code for r in active_rows}
    active_positions = {r.position_code for r in active_rows}

    # Rule 1: Board != Supervisory
    if body_code == "BOARD" and "SUPERVISORY" in active_bodies:
        raise SegregationViolation(
            "person is already active on SUPERVISORY; cannot also sit " "on BOARD (D5 rule 1)",
            rule="board_supervisory",
        )
    if body_code == "SUPERVISORY" and "BOARD" in active_bodies:
        raise SegregationViolation(
            "person is already active on BOARD; cannot also sit on " "SUPERVISORY (D5 rule 1)",
            rule="board_supervisory",
        )

    # Rule 2: Chair != Treasurer
    if position_code == "CHAIR" and "TREASURER" in active_positions:
        raise SegregationViolation(
            "person is already active as TREASURER; cannot also be " "CHAIR (D5 rule 2)",
            rule="chair_treasurer",
        )
    if position_code == "TREASURER" and "CHAIR" in active_positions:
        raise SegregationViolation(
            "person is already active as CHAIR; cannot also be " "TREASURER (D5 rule 2)",
            rule="chair_treasurer",
        )

    # Rule 3: Treasurer != teller (teller is an RBAC role, not a body)
    if position_code == "TREASURER":
        role_name = _role_name_for_user(person_user_id)
        if role_name == "teller":
            raise SegregationViolation(
                "person holds the teller RBAC role; cannot also be " "TREASURER (D5 rule 3)",
                rule="treasurer_teller",
            )


def appoint(
    *,
    tenant_id: int,
    body_code: str,
    position_code: str,
    person_user_id: int,
    term_start: dt.date,
    term_end: dt.date | None = None,
    appointment_source: str = "ELECTED",
    entity_type: str = "SACCO",
    entity_id: int | None = None,
    actor_id: int | None = None,
) -> GovernanceMember:
    """Insert a governance_members row. Validates first. Caller commits.

    entity_type and entity_id default to SACCO + tenant_id; v1 clients
    need not pass them. validate_appointment rejects any other combo.
    """
    validate_appointment(
        tenant_id=tenant_id,
        body_code=body_code,
        position_code=position_code,
        person_user_id=person_user_id,
        term_start=term_start,
        entity_type=entity_type,
        entity_id=entity_id,
    )

    row = GovernanceMember(
        tenant_id=tenant_id,
        entity_type=entity_type,
        entity_id=entity_id if entity_id is not None else tenant_id,
        body_code=body_code,
        position_code=position_code,
        person_user_id=person_user_id,
        term_start=term_start,
        term_end=term_end,
        appointment_source=appointment_source,
    )
    db.session.add(row)
    db.session.flush()
    from ....core.security.audit import emit_audit_event

    emit_audit_event(
        action="create",
        entity="governance_member",
        entity_id=row.id,
        new_value={
            "body_code": body_code,
            "position_code": position_code,
            "person_user_id": person_user_id,
            "status": "ACTIVE",
            "term_start": str(term_start),
            "term_end": str(term_end) if term_end is not None else None,
            "appointment_source": appointment_source,
        },
        actor_user_id=actor_id,
    )
    return row


def remove(
    *,
    member_id: int,
    removed_reason: str,
    actor_id: int | None = None,
) -> GovernanceMember:
    """Set status=REMOVED, removed_reason, removed_at=now(). Caller commits.

    Emits ``governance.removed`` audit event (D15) after flush. actor_id
    is the user performing the removal; None falls back to the session
    user via emit_audit_event.
    """
    row = db.session.get(GovernanceMember, member_id)
    if row is None:
        raise GovernanceError(f"governance_members id={member_id} not found")
    if row.status != "ACTIVE":
        raise GovernanceError(
            f"cannot remove row in status={row.status!r}; " f"only ACTIVE rows are removable"
        )
    row.status = "REMOVED"
    row.removed_reason = removed_reason
    row.removed_at = dt.datetime.now(dt.UTC)
    db.session.flush()
    from ....core.security.audit import emit_audit_event

    emit_audit_event(
        action="update",
        entity="governance_member",
        entity_id=row.id,
        old_value={"status": "ACTIVE"},
        new_value={
            "status": "REMOVED",
            "removed_reason": removed_reason,
            "removed_at": row.removed_at.isoformat(),
        },
        actor_user_id=actor_id,
    )
    return row
