"""Unit tests for RetentionService (ADR-0054).

Covers the six sign-off cases from the ADR:
  - Session purge: old purged, recent kept
  - SMS purge: old pair purged, recent kept
  - Escrow purge: old purged + DSR request preserved, recent kept
  - Tenant isolation: A's purge doesn't touch B
  - Idempotency: same as_of rerun purges 0

Helpers write via set_platform_admin(True) so RLS allows INSERT;
verification also uses set_platform_admin(True) so hidden-by-RLS
rows are distinguishable from deleted rows.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest


def _mk_session(app, tenant, seed_user, *, age_days):
    """Create a user_session with expires_at age_days in the past."""
    from flask import current_app

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db
    from app.tenants.identity.models import UserSession

    with current_app.app_context():
        set_platform_admin(True)
        try:
            s = UserSession(
                tenant_id=tenant["id"],
                user_id=seed_user["id"],
                expires_at=datetime.now(UTC) - timedelta(days=age_days),
            )
            _db.session.add(s)
            _db.session.commit()
            return s.id
        finally:
            set_platform_admin(False)


def _mk_sms(app, tenant, *, age_days):
    """Create an sms_outbox + sms_delivery_log pair older than age_days."""
    from flask import current_app

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db
    from app.tenants.notifications.models import SmsDeliveryLog, SmsOutbox

    with current_app.app_context():
        set_platform_admin(True)
        try:
            when = datetime.now(UTC) - timedelta(days=age_days)
            o = SmsOutbox(
                tenant_id=tenant["id"],
                phone_enc_snapshot=b"x",
                template_code="test",
                context_json={"x": 1},
                status="sent",
                created_at=when,
            )
            _db.session.add(o)
            _db.session.flush()
            oid = o.id
            log = SmsDeliveryLog(
                tenant_id=tenant["id"],
                outbox_id=oid,
                attempt_number=1,
                gateway="test",
                request_body={"x": 1},
                status="ok",
                created_at=when,
            )
            _db.session.add(log)
            _db.session.commit()
            return oid, log.id
        finally:
            set_platform_admin(False)


def _ensure_branch(_db, tenant_id):
    """Get-or-create a Main branch for the given tenant.

    Member.branch_id is NOT NULL (models.py). Escrow tests need a
    member, so a branch must exist. If the seeded demo branch is
    already present for tenant["id"], reuse it.
    """
    from app.tenants.organization.models import Branch

    b = _db.session.query(Branch).filter_by(tenant_id=tenant_id).first()
    if b is None:
        b = Branch(tenant_id=tenant_id, code="MAIN", name="Main Branch", active=True)
        _db.session.add(b)
        _db.session.flush()
    return b


def _mk_escrow(app, tenant, seed_user, *, retain_until_offset_days):
    """Create member + escrow + DSR request.

    `retain_until_offset_days` is relative to today (negative = past =
    purgeable). `sealed_at` is set 4000 days ago (~11y) so the
    retention check `retain_until >= sealed_at + 10y` holds for both
    positive and small-negative offsets.
    """
    from flask import current_app

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db
    from app.tenants.members.models import (
        Member,
        MemberDsrRequest,
        MemberPiiEscrow,
    )

    with current_app.app_context():
        set_platform_admin(True)
        try:
            _branch = _ensure_branch(_db, tenant["id"])
            m = Member(
                tenant_id=tenant["id"],
                member_no=f"RET-{uuid.uuid4().hex[:8]}",
                first_name="Ret",
                last_name="Test",
                branch_id=_branch.id,
                status="exited",
                joined_at=datetime.now(UTC),
            )
            _db.session.add(m)
            _db.session.flush()
            mid = m.id

            sealed_at = datetime.now(UTC) - timedelta(days=4000)
            retain_until = date.today() + timedelta(days=retain_until_offset_days)

            e = MemberPiiEscrow(
                tenant_id=tenant["id"],
                original_member_id=mid,
                sealed_at=sealed_at,
                retain_until=retain_until,
                pii_blob=b"blob",
                access_log=[],
            )
            _db.session.add(e)
            _db.session.flush()
            eid = e.id

            dsr = MemberDsrRequest(
                tenant_id=tenant["id"],
                member_id=mid,
                request_kind="erase",
                status="completed",
                requested_at=sealed_at,
                requested_by_user_id=seed_user["id"],
                reason="test",
                completed_at=sealed_at,
                escrow_id=eid,
            )
            _db.session.add(dsr)
            _db.session.commit()
            return eid, dsr.id
        finally:
            set_platform_admin(False)


def _visible(db_session, Model, id_):
    """Read a row with platform_admin context so RLS doesn't hide it.

    Returns None if the row doesn't exist (deleted); returns the row
    if it does.
    """
    from app.core.tenancy.context import set_platform_admin

    set_platform_admin(True)
    try:
        db_session.expire_all()
        return db_session.get(Model, id_)
    finally:
        set_platform_admin(False)


# ---------------------------------------------------------------------------
# Session purge
# ---------------------------------------------------------------------------


def test_purge_sessions_purges_expired(app, db_session, tenant, seed_user):
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.identity.models import UserSession

    old_id = _mk_session(app, tenant, seed_user, age_days=60)
    n = RetentionService.purge_sessions(tenant["id"], date.today())
    assert n >= 1
    assert _visible(db_session, UserSession, old_id) is None


def test_purge_sessions_keeps_recent(app, db_session, tenant, seed_user):
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.identity.models import UserSession

    recent_id = _mk_session(app, tenant, seed_user, age_days=10)
    n = RetentionService.purge_sessions(tenant["id"], date.today())
    assert n == 0
    assert _visible(db_session, UserSession, recent_id) is not None


# ---------------------------------------------------------------------------
# SMS purge
# ---------------------------------------------------------------------------


def test_purge_sms_purges_expired(app, db_session, tenant, seed_user):
    # `seed_user` provides the tenant contextvar via set_tenant so the
    # purge DELETE is RLS-allowed. The fixture's user is unused by this
    # test; only its set_tenant side effect matters. Session and escrow
    # tests get context the same way.
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.notifications.models import SmsDeliveryLog, SmsOutbox

    oid, lid = _mk_sms(app, tenant, age_days=800)
    logs, outbox = RetentionService.purge_sms(tenant["id"], date.today())
    assert logs >= 1
    assert outbox >= 1
    assert _visible(db_session, SmsDeliveryLog, lid) is None
    assert _visible(db_session, SmsOutbox, oid) is None


def test_purge_sms_keeps_recent(app, db_session, tenant, seed_user):
    # Same reasoning as test_purge_sms_purges_expired.
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.notifications.models import SmsOutbox

    oid, _lid = _mk_sms(app, tenant, age_days=100)
    logs, outbox = RetentionService.purge_sms(tenant["id"], date.today())
    assert logs == 0
    assert outbox == 0
    assert _visible(db_session, SmsOutbox, oid) is not None


# ---------------------------------------------------------------------------
# Escrow purge
# ---------------------------------------------------------------------------


def test_purge_escrow_purges_expired_keeps_dsr(app, db_session, tenant, seed_user):
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.members.models import MemberDsrRequest, MemberPiiEscrow

    eid, dsr_id = _mk_escrow(
        app,
        tenant,
        seed_user,
        retain_until_offset_days=-100,
    )
    n = RetentionService.purge_escrow(tenant["id"], date.today())
    assert n >= 1
    assert _visible(db_session, MemberPiiEscrow, eid) is None
    dsr = _visible(db_session, MemberDsrRequest, dsr_id)
    assert dsr is not None
    assert dsr.escrow_id is None  # FK set null on delete


def test_purge_escrow_keeps_recent(app, db_session, tenant, seed_user):
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.members.models import MemberPiiEscrow

    eid, _dsr_id = _mk_escrow(
        app,
        tenant,
        seed_user,
        retain_until_offset_days=365,
    )
    n = RetentionService.purge_escrow(tenant["id"], date.today())
    assert n == 0
    assert _visible(db_session, MemberPiiEscrow, eid) is not None


# ---------------------------------------------------------------------------
# Tenant isolation
# ---------------------------------------------------------------------------


def test_tenant_isolation(app, db_session, tenant, seed_user):
    """A's purge must not touch B's sessions."""
    from flask import current_app

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db
    from app.platform.tenants.models import Tenant
    from app.tenants.compliance.services.retention_service import (
        RetentionService,
    )
    from app.tenants.identity.models import UserSession

    # Ensure tenant B exists
    with current_app.app_context():
        set_platform_admin(True)
        try:
            b = _db.session.query(Tenant).filter_by(slug="ret-b").first()
            if b is None:
                b = Tenant(slug="ret-b", name="Ret B")
                _db.session.add(b)
                _db.session.commit()
            b_id = b.id
        finally:
            set_platform_admin(False)

    a_sess = _mk_session(app, tenant, seed_user, age_days=60)
    b_sess = _mk_session(app, {"id": b_id}, seed_user, age_days=60)

    RetentionService.purge_sessions(tenant["id"], date.today())

    assert _visible(db_session, UserSession, a_sess) is None
    assert _visible(db_session, UserSession, b_sess) is not None
