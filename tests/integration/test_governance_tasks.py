"""Task tests for expire_governance_terms_all_tenants
(Phase 10.3a Session 3, ADR-0057 D6).

Mirrors the interest/penalty task test pattern from Phase 10.2: call the
task synchronously (no broker), pass an explicit as_of to simulate any
date. Governs the ACTIVE -> EXPIRED transition — nothing else.

GovernanceMember has no FK to the catalogues (ADR-0057 D12: FKs enforced
at application layer), so these tests seed terms directly without
seeding catalogue rows.
"""

import datetime as dt
import json

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tasks.governance_tasks import expire_governance_terms_all_tenants
from app.tenants.audit.models import AuditLog
from app.tenants.governance.models import GovernanceMember


def _seed_term(
    app, tenant, *, term_start, term_end, status="ACTIVE", body_code="BOARD", person_user_id=1
):
    """Create a governance term directly (bypasses catalogue FK since
    governance_members has none)."""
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
                term_start=term_start,
                term_end=term_end,
                status=status,
                appointment_source="ELECTED",
            )
            db.session.add(row)
            db.session.commit()
            return row.id
        finally:
            clear_tenant()


def _get_status(app, tenant, row_id):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            row = db.session.get(GovernanceMember, row_id)
            return row.status if row else None
        finally:
            clear_tenant()


def test_task_expires_past_due_active_terms(app, tenant):
    row_id = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 1, 1),
        term_end=dt.date(2024, 12, 31),
        status="ACTIVE",
    )
    result = expire_governance_terms_all_tenants(
        as_of=dt.date(2026, 1, 1),
    )
    assert result["errors"] == []
    assert result["total_expired"] >= 1
    assert _get_status(app, tenant, row_id) == "EXPIRED"


def test_task_skips_future_dated_terms(app, tenant):
    row_id = _seed_term(
        app,
        tenant,
        term_start=dt.date(2026, 1, 1),
        term_end=dt.date(2030, 12, 31),
        status="ACTIVE",
    )
    # as_of is before term_end
    result = expire_governance_terms_all_tenants(
        as_of=dt.date(2026, 6, 1),
    )
    assert result["errors"] == []
    assert _get_status(app, tenant, row_id) == "ACTIVE"


def test_task_does_not_touch_non_active_rows(app, tenant):
    """EXPIRED / REMOVED / RESIGNED rows are not in the WHERE clause."""
    row_id = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 1, 1),
        term_end=dt.date(2024, 12, 31),
        status="REMOVED",
    )
    result = expire_governance_terms_all_tenants(
        as_of=dt.date(2026, 1, 1),
    )
    # REMOVED row's status unchanged
    assert _get_status(app, tenant, row_id) == "REMOVED"
    assert result["errors"] == []


def test_expire_emits_per_row_audit_event(app, tenant):
    """Each expired row produces one governance.expired audit event
    with the D15 system-event shape (user_id NULL, action=update,
    entity=governance_member)."""
    id_a = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 1, 1),
        term_end=dt.date(2024, 12, 31),
    )
    id_b = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 6, 1),
        term_end=dt.date(2024, 12, 31),
        body_code="SUPERVISORY",
    )
    result = expire_governance_terms_all_tenants(as_of=dt.date(2026, 1, 1))
    assert result["errors"] == []
    assert result["total_expired"] >= 2

    with app.app_context():
        rows = (
            db.session.query(AuditLog)
            .filter(
                AuditLog.entity == "governance_member",
                AuditLog.entity_id.in_([id_a, id_b]),
                AuditLog.action == "update",
            )
            .order_by(AuditLog.id)
            .all()
        )
        assert len(rows) == 2
        for row in rows:
            assert row.user_id is None
            assert json.loads(row.old_value) == {"status": "ACTIVE"}
            new = json.loads(row.new_value)
            assert new["status"] == "EXPIRED"
            assert "expired_at" in new
            assert new["as_of"] == "2026-01-01"


def test_expire_audit_chain_links_rows(app, tenant):
    """Consecutive per-row audit writes in one tenant chain to each
    other via prev_hash -> row_hash."""
    id_a = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 1, 1),
        term_end=dt.date(2024, 12, 31),
    )
    id_b = _seed_term(
        app,
        tenant,
        term_start=dt.date(2020, 6, 1),
        term_end=dt.date(2024, 12, 31),
        body_code="SUPERVISORY",
    )
    result = expire_governance_terms_all_tenants(as_of=dt.date(2026, 1, 1))
    assert result["errors"] == []
    assert result["total_expired"] >= 2

    with app.app_context():
        rows = (
            db.session.query(AuditLog)
            .filter(
                AuditLog.entity == "governance_member",
                AuditLog.entity_id.in_([id_a, id_b]),
                AuditLog.action == "update",
            )
            .order_by(AuditLog.id)
            .all()
        )
        assert len(rows) == 2
        assert rows[1].prev_hash == rows[0].row_hash
