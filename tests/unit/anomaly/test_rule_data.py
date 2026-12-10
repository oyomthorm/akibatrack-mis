"""Unit tests for data-category anomaly rules (ADR-0052 D8 + R9).

Two rules land; one deferred. Tests cover the two landed rules.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.anomaly.registry import get_rule
from app.core.anomaly.rules import data_rules  # -- registers rules
from app.core.anomaly.types import AlertContext

pytestmark = [pytest.mark.usefixtures("http_client")]


@pytest.fixture(autouse=True)
def _clean_data_tables(app):
    """Delete DSR tables before/after each test (isolation).

    No nested app.app_context() and no clear_all(). Both were R7/R13
    bugs: the nested context leaves the request-scoped session
    inconsistent, and clear_all() wipes the tenancy contextvar so
    subsequent test-body INSERTs hit RLS. Same fix applied to
    test_anomaly_dashboard.py and test_anomaly_workflow.py.
    """
    from sqlalchemy import text

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db

    def _clean():
        set_platform_admin(True)
        try:
            with db.engine.begin() as conn:
                conn.execute(text('DELETE FROM "member_dsr_requests"'))
                conn.execute(text('DELETE FROM "member_pii_escrow"'))
        finally:
            set_platform_admin(False)

    _clean()
    yield
    _clean()


# ---------------------------------------------------------------------------
# Fixtures (helpers)
# ---------------------------------------------------------------------------


def _ensure_role(db_session, tenant, name="tenant_admin"):
    from app.tenants.identity.models import Role

    role = db_session.query(Role).filter_by(tenant_id=tenant["id"], name=name).first()
    if role is not None:
        return role
    role = Role(tenant_id=tenant["id"], name=name, description="Test role")
    db_session.add(role)
    db_session.commit()
    return role


def _make_user(db_session, tenant, suffix="001"):
    from app.tenants.identity.models import User

    role = _ensure_role(db_session, tenant)
    user = User(
        tenant_id=tenant["id"],
        username=f"data_user_{suffix}",
        email=f"data_{suffix}@test.local",
        password_hash="x",
        role_id=role.id,
        active=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _ensure_branch(db_session, tenant):
    from app.tenants.organization.models import Branch

    branch = db_session.query(Branch).filter_by(tenant_id=tenant["id"]).first()
    if branch is not None:
        return branch
    branch = Branch(tenant_id=tenant["id"], name="Main", code="MAIN")
    db_session.add(branch)
    db_session.commit()
    return branch


def _make_member(db_session, tenant, suffix="001"):
    from app.core.security.crypto import encrypt_sql
    from app.tenants.members.models import Member

    branch = _ensure_branch(db_session, tenant)
    member = Member(
        member_no=f"DATA-{suffix}",
        first_name="Data",
        last_name="Member",
        nin_hash=f"ninhash-data-{suffix}",
        phone_enc=encrypt_sql("+256700000000"),
        phone_hash=f"phonehash-data-{suffix}",
        date_of_birth=datetime(1990, 1, 1).date(),
        gender="female",
        branch_id=branch.id,
        status="active",
        joined_at=datetime.now(UTC),
    )
    db_session.add(member)
    db_session.commit()
    return member


def _make_dsr_erasure(db_session, tenant, member, actor_user_id, when=None):
    from app.tenants.members.models import MemberDsrRequest

    when = when or datetime.now(UTC)
    dsr = MemberDsrRequest(
        tenant_id=tenant["id"],
        member_id=member.id,
        request_kind="erase",
        status="completed",
        requested_at=when,
        requested_by_user_id=actor_user_id,
        reason="test",
        completed_at=when,
    )
    db_session.add(dsr)
    db_session.commit()
    return dsr


def _make_escrow(db_session, tenant, member, access_entries):
    from app.tenants.members.models import MemberPiiEscrow

    now = datetime.now(UTC)
    escrow = MemberPiiEscrow(
        tenant_id=tenant["id"],
        original_member_id=member.id,
        sealed_at=now,
        retain_until=now.date() + timedelta(days=3653),
        pii_blob=b"test-blob",
        access_log=access_entries,
    )
    db_session.add(escrow)
    db_session.commit()
    return escrow


# ---------------------------------------------------------------------------
# data.dsr_burst
# ---------------------------------------------------------------------------


def test_dsr_burst_positive(db_session, tenant):
    user = _make_user(db_session, tenant, "DB-POS")
    now = datetime.now(UTC)
    for i in range(5):
        member = _make_member(db_session, tenant, f"DB-POS-{i}")
        _make_dsr_erasure(
            db_session,
            tenant,
            member,
            user.id,
            when=now - timedelta(minutes=i * 5),
        )

    rule = get_rule("data.dsr_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={
            "user_id": user.id,
            "member_id": member.id,
        },
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "data.dsr_burst"
    assert draft.severity == "P2"
    assert draft.entity_id == user.id


def test_dsr_burst_negative(db_session, tenant):
    user = _make_user(db_session, tenant, "DB-NEG")
    now = datetime.now(UTC)
    for i in range(4):
        member = _make_member(db_session, tenant, f"DB-NEG-{i}")
        _make_dsr_erasure(
            db_session,
            tenant,
            member,
            user.id,
            when=now - timedelta(minutes=i * 5),
        )

    rule = get_rule("data.dsr_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={"user_id": user.id, "member_id": member.id},
    )
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# data.dsr_escrow_read_burst
# ---------------------------------------------------------------------------


def test_escrow_read_burst_positive(db_session, tenant):
    user = _make_user(db_session, tenant, "EB-POS")
    member = _make_member(db_session, tenant, "EB-POS-M")
    now = datetime.now(UTC)

    entries = [
        {
            "accessed_at": (now - timedelta(hours=i)).isoformat(),
            "accessed_by_user_id": user.id,
            "reason": f"test read {i}",
        }
        for i in range(3)
    ]
    escrow = _make_escrow(db_session, tenant, member, entries)

    rule = get_rule("data.dsr_escrow_read_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={"user_id": user.id, "escrow_id": escrow.id},
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "data.dsr_escrow_read_burst"
    assert draft.severity == "P1"
    assert draft.entity_id == user.id


def test_escrow_read_burst_negative(db_session, tenant):
    user = _make_user(db_session, tenant, "EB-NEG")
    member = _make_member(db_session, tenant, "EB-NEG-M")
    now = datetime.now(UTC)

    # Only 2 reads within 24h (threshold is 3)
    entries = [
        {
            "accessed_at": (now - timedelta(hours=i)).isoformat(),
            "accessed_by_user_id": user.id,
            "reason": f"test read {i}",
        }
        for i in range(2)
    ]
    escrow = _make_escrow(db_session, tenant, member, entries)

    rule = get_rule("data.dsr_escrow_read_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={"user_id": user.id, "escrow_id": escrow.id},
    )
    assert rule.fn(ctx) is None
