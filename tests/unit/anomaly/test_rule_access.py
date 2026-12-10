"""Unit tests for access-category anomaly rules (ADR-0052 D8 + R6, R7).

Two rules land; two deferred. Tests cover the two landed rules.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.anomaly.registry import get_rule
from app.core.anomaly.rules import access_rules  # -- registers rules
from app.core.anomaly.types import AlertContext

pytestmark = [pytest.mark.usefixtures("http_client")]


@pytest.fixture(autouse=True)
def _clean_user_sessions(app):
    """Delete all user_sessions before each test (isolation workaround).

    The global _wipe_tenant_tables fixture at app/conftest.py does not
    run for tests/unit/anomaly/ (conftest discovery stops at tests/).
    Without this cleanup, one test's login session leaks into the next
    test's access-rule query and produces false positives.

    See handoff section 8 for the general trap. Permanent fix is to
    move _wipe_tenant_tables to a root-level conftest.py; local
    cleanup is the interim mitigation.
    """
    from sqlalchemy import text

    from app.core.tenancy.context import clear_all, set_platform_admin
    from app.extensions import db

    with app.app_context():
        set_platform_admin(True)
        try:
            with db.engine.begin() as conn:
                conn.execute(text('DELETE FROM "user_sessions"'))
        finally:
            clear_all()
    yield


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
        username=f"testuser_{suffix}",
        email=f"user_{suffix}@test.local",
        password_hash="x",
        role_id=role.id,
        active=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _make_session(db_session, tenant, user, ip="127.0.0.1", created_at=None):
    from app.tenants.identity.models import UserSession

    kwargs = {
        "tenant_id": tenant["id"],
        "user_id": user.id,
        "ip": ip,
    }
    if created_at is not None:
        kwargs["created_at"] = created_at
    sess = UserSession(**kwargs)
    db_session.add(sess)
    db_session.commit()
    return sess


# ---------------------------------------------------------------------------
# access.login_failure_burst
# ---------------------------------------------------------------------------


def test_login_failure_burst_positive(db_session, tenant):
    user = _make_user(db_session, tenant, "LFB-POS")
    rule = get_rule("access.login_failure_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={
            "username": user.username,
            "failed_logins": 5,
            "user_id": user.id,
            "ip": "1.2.3.4",
        },
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "access.login_failure_burst"
    assert draft.severity == "P2"
    assert draft.entity_id == user.id


def test_login_failure_burst_negative(db_session, tenant):
    user = _make_user(db_session, tenant, "LFB-NEG")
    rule = get_rule("access.login_failure_burst")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={
            "username": user.username,
            "failed_logins": 3,
            "user_id": user.id,
            "ip": "1.2.3.4",
        },
    )
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# access.unusual_login_time
# ---------------------------------------------------------------------------


def test_unusual_login_time_positive(db_session, tenant):
    user = _make_user(db_session, tenant, "ULT-POS")
    now = datetime.now(UTC)

    # 10 historical sessions at 14:00 UTC over prior 30 days
    for i in range(10):
        d = now - timedelta(days=i + 1)
        s = d.replace(hour=14, minute=0, second=0, microsecond=0)
        _make_session(db_session, tenant, user, created_at=s)

    # Today's session at 03:00 UTC -- hour not in history
    today_unusual = now.replace(hour=3, minute=0, second=0, microsecond=0)
    _make_session(db_session, tenant, user, created_at=today_unusual)

    rule = get_rule("access.unusual_login_time")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "access.unusual_login_time"
    assert draft.severity == "P3"
    assert draft.entity_id == user.id


def test_unusual_login_time_negative(db_session, tenant):
    user = _make_user(db_session, tenant, "ULT-NEG")
    now = datetime.now(UTC)

    # 10 historical sessions at 14:00 UTC
    for i in range(10):
        d = now - timedelta(days=i + 1)
        s = d.replace(hour=14, minute=0, second=0, microsecond=0)
        _make_session(db_session, tenant, user, created_at=s)

    # Today's session also at 14:00 UTC -- hour matches history
    today_usual = now.replace(hour=14, minute=0, second=0, microsecond=0)
    _make_session(db_session, tenant, user, created_at=today_usual)

    rule = get_rule("access.unusual_login_time")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    assert rule.fn(ctx) is None
