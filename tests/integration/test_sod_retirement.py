"""Integration tests for ops/scripts/migrate_sod_mode.py (ADR-0058 D7).

Runs the CLI as a subprocess against the test DB. This is the safety net
that would have caught the RLS bug in the initial Gate 1g delivery:
`tenant_configs` has RLS, and the CLI must run with platform-admin
context spanning the entire migration (not just the tenant enumeration).

Subprocess invocations inherit FLASK_ENV / DATABASE_URL / TEST_DATABASE_URL
from the pytest process. Same DB; pytest's session needs expire_all()
before re-reading post-subprocess commits.
"""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from app.core.security.sod import SOD_FULL, SOD_LIMITED
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant, TenantConfig
from app.tenants.audit.models import AuditLog


@contextmanager
def _in_tenant(app, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            yield
        finally:
            clear_tenant()


def _set_config(app, tenant, settings):
    with _in_tenant(app, tenant):
        config = TenantConfig.query.filter_by(tenant_id=tenant["id"]).one_or_none()
        if config is None:
            config = TenantConfig(
                tenant_id=tenant["id"],
                settings=settings,
            )
            db.session.add(config)
        else:
            config.settings = settings
        db.session.commit()


def _get_config(app, tenant):
    with _in_tenant(app, tenant):
        db.session.expire_all()
        config = TenantConfig.query.filter_by(tenant_id=tenant["id"]).one_or_none()
        return dict(config.settings) if config and config.settings else {}


def _run_cli(*args):
    repo = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    # Subprocess must hit the DB this pytest session writes to. The
    # parent shell may carry DATABASE_URL=sacco_dev (per session-
    # opening block); pin to TEST_DATABASE_URL so 'acme' (fixture-
    # created in sacco_test) is visible.
    if env.get("TEST_DATABASE_URL"):
        env["DATABASE_URL"] = env["TEST_DATABASE_URL"]
    result = subprocess.run(
        [sys.executable, "ops/scripts/migrate_sod_mode.py", *args],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def _audit_count(tenant_id, action):
    return AuditLog.query.filter_by(
        action=action,
        tenant_id=tenant_id,
    ).count()


def test_flag_true_migrates_to_limited(app, tenant):
    _set_config(app, tenant, {"allow_self_approval_small": True})
    rc, out = _run_cli("--tenant-slug=acme")
    assert rc == 0, out
    settings = _get_config(app, tenant)
    assert settings.get("sod_operating_mode") == SOD_LIMITED
    assert "allow_self_approval_small" not in settings


def test_flag_false_migrates_to_full(app, tenant):
    _set_config(app, tenant, {"allow_self_approval_small": False})
    rc, out = _run_cli("--tenant-slug=acme")
    assert rc == 0, out
    settings = _get_config(app, tenant)
    assert settings.get("sod_operating_mode") == SOD_FULL
    assert "allow_self_approval_small" not in settings


def test_flag_absent_migrates_to_full(app, tenant):
    _set_config(app, tenant, {})
    rc, out = _run_cli("--tenant-slug=acme")
    assert rc == 0, out
    settings = _get_config(app, tenant)
    assert settings.get("sod_operating_mode") == SOD_FULL


def test_idempotent_when_already_migrated(app, tenant):
    _set_config(app, tenant, {"sod_operating_mode": SOD_FULL})
    rc, out = _run_cli("--tenant-slug=acme")
    assert rc == 0, out
    settings = _get_config(app, tenant)
    assert settings.get("sod_operating_mode") == SOD_FULL
    assert "1 already migrated" in out


def test_dry_run_does_not_write(app, tenant):
    _set_config(app, tenant, {"allow_self_approval_small": True})
    rc, out = _run_cli("--tenant-slug=acme", "--dry-run")
    assert rc == 0, out
    settings = _get_config(app, tenant)
    assert "sod_operating_mode" not in settings
    assert settings.get("allow_self_approval_small") is True


def test_migration_emits_audit_row(app, tenant):
    _set_config(app, tenant, {"allow_self_approval_small": True})
    with _in_tenant(app, tenant):
        before = _audit_count(tenant["id"], "sod.mode_changed")
    rc, out = _run_cli("--tenant-slug=acme")
    assert rc == 0, out
    with _in_tenant(app, tenant):
        db.session.expire_all()
        after = _audit_count(tenant["id"], "sod.mode_changed")
    assert after == before + 1
