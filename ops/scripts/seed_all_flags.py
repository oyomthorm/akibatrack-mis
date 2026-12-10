"""Re-seed feature flags for every tenant.

The autouse fixture `_reset_feature_flags` in app/conftest.py wipes
every row from tenant_feature_flags before and after every test. That
is correct for test isolation but destroys the dev seed data when a
pytest session ends. After any pytest run in the dev environment, all
four tenants (demo, vsla-demo, sacco-shell, vsla-shell) have no
sms_notifications flag and SMS delivery is silently broken.

This script restores sms_notifications=enabled for every tenant.

Per-tenant pattern is: set_tenant + SET LOCAL app.current_tenant +
SET LOCAL app.is_platform_admin + commit. That pattern has worked
reliably every time it was run standalone (seed_demo_flag.py and
several ad hoc scripts during Phase 8.5 debugging).

Idempotent: safe to run repeatedly.

Usage:
    python ops/scripts/seed_all_flags.py

Longer-term fix (deferred to a dedicated session, tracked in
docs/23_handoff.md section 8):
    Make `_reset_feature_flags` NOT autouse -- scope the wipe to only
    the tests that create flag rows they need cleaned up. That would
    let seed data survive test runs without a manual re-seed step.
"""
import os
import sys

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
os.chdir(_REPO_ROOT)
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_dotenv = _REPO_ROOT / ".env"
if _dotenv.exists():
    with open(_dotenv, "r", encoding="utf-8", newline=None) as f:
        for raw in f:
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v

from sqlalchemy import text

from app import create_app
from app.core.tenancy.context import set_platform_admin, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.features.models import TenantFeatureFlag


def main() -> int:
    app = create_app()
    touched = 0
    with app.app_context():
        set_platform_admin(True)
        for t in Tenant.query.all():
            try:
                set_tenant(t)
                db.session.execute(
                    text(f"SET LOCAL app.current_tenant = {t.id}")
                )
                db.session.execute(
                    text("SET LOCAL app.is_platform_admin = 'true'")
                )
                flag = TenantFeatureFlag.query.filter_by(
                    tenant_id=t.id, flag="sms_notifications",
                ).first()
                if flag is None:
                    db.session.add(TenantFeatureFlag(
                        tenant_id=t.id,
                        flag="sms_notifications",
                        enabled=True,
                    ))
                    db.session.commit()
                    print(f"  {t.slug} (id={t.id}): CREATED enabled")
                    touched += 1
                elif not flag.enabled:
                    flag.enabled = True
                    db.session.commit()
                    print(f"  {t.slug} (id={t.id}): ENABLED")
                    touched += 1
                else:
                    db.session.commit()
                    print(f"  {t.slug} (id={t.id}): already enabled")
            except Exception as e:
                db.session.rollback()
                print(
                    f"  {t.slug} (id={t.id}): FAILED -- "
                    f"{type(e).__name__}: {e}"
                )
    print(f"\nDone. Touched {touched} tenant(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())