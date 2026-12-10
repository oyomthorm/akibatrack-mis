"""Integration tests for the retention Celery task (ADR-0054).

Covers the two sign-off cases:
  - Task runs across tenants, returns the expected result shape
  - Task is idempotent: re-run purges 0

No http_client needed — the task is self-contained (it establishes
its own platform-admin enumeration and per-tenant contexts).
"""

from datetime import UTC, date, datetime, timedelta

import pytest


def _mk_old_session(app, tenant, seed_user):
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
                expires_at=datetime.now(UTC) - timedelta(days=60),
            )
            _db.session.add(s)
            _db.session.commit()
            return s.id
        finally:
            set_platform_admin(False)


def test_task_runs_across_tenants(app, db_session, tenant, seed_user):
    from app.tasks.retention_tasks import purge_expired_records
    from app.tenants.identity.models import UserSession

    old_id = _mk_old_session(app, tenant, seed_user)

    result = purge_expired_records()

    # Shape
    assert set(result.keys()) >= {
        "sessions",
        "sms_logs",
        "sms_outbox",
        "escrow",
        "tenants",
        "errors",
    }
    assert result["tenants"] >= 1
    assert result["sessions"] >= 1
    assert result["errors"] == []

    # Row gone (verified with platform_admin so RLS doesn't hide it)
    from app.core.tenancy.context import set_platform_admin

    set_platform_admin(True)
    try:
        db_session.expire_all()
        assert db_session.get(UserSession, old_id) is None
    finally:
        set_platform_admin(False)


def test_task_is_idempotent(app, db_session, tenant, seed_user):
    from app.tasks.retention_tasks import purge_expired_records

    _mk_old_session(app, tenant, seed_user)

    first = purge_expired_records()
    second = purge_expired_records()

    assert first["sessions"] >= 1
    assert second["sessions"] == 0
    assert second["sms_logs"] == 0
    assert second["sms_outbox"] == 0
    assert second["escrow"] == 0
