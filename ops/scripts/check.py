"""Quick health summary of the dev DB (RLS-aware).

Usage:
    python check.py

Two sections:

  1. Demo-tenant report. Verifies the tenant provisioned by
     `flask seed-demo-sacco` is intact: the tenant row exists, the
     expected staff users are present and active with the right
     roles, and the catalogue (branches, products, GL accounts) is
     seeded.

  2. Global table counts. Run with the demo tenant's context set,
     so tenant-scoped tables report the demo's view rather than
     zero rows.

Exit code is 0 if the demo tenant is healthy, 1 otherwise. The
demo slug is overridable via the DEMO_SLUG environment variable
(default: "test-sacco", per docs/phase3_state.md section 1).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Allow running from anywhere (`python ops/scripts/check.py` or
# `python -m ops.scripts.check`) by ensuring the repo root is on
# sys.path before `app` is imported.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sqlalchemy import text

from app import create_app
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db

#: Slug of the demo tenant provisioned by `flask seed-demo-sacco`.
#: Overridable for ad-hoc checks against a different dev tenant.
DEMO_SLUG = os.environ.get("DEMO_SLUG", "demo")

#: Staff users the demo seed is expected to have created, with the
#: role each should hold. See docs/phase3_state.md section 1.
EXPECTED_DEMO_USERS = (
    ("admin", "tenant_admin"),
    ("manager1", "manager"),
    ("teller1", "teller"),
    ("accountant1", "accountant"),
    ("auditor1", "auditor"),
)

#: Catalogue a demo SACCO needs to be usable. Each entry is
#: (label, SQL, expected_minimum). A count below the minimum marks
#: the tenant unhealthy.
EXPECTED_CATALOGUE = (
    ("branches", "SELECT COUNT(*) FROM branches WHERE tenant_id = :tid", 1),
    ("savings_products",
     "SELECT COUNT(*) FROM savings_products WHERE tenant_id = :tid", 4),
    ("share_products",
     "SELECT COUNT(*) FROM share_products WHERE tenant_id = :tid", 1),
    ("gl_accounts",
     "SELECT COUNT(*) FROM gl_accounts WHERE tenant_id = :tid", 21),
)


# ---------------------------------------------------------------------------
# Demo report
# ---------------------------------------------------------------------------


def _check_users(tid: int) -> bool:
    """Verify the expected demo users exist, are active, and have the
    expected role. Returns True if all are correct.
    """
    from app.tenants.identity.models import User

    print("  Users:")
    ok = True
    for username, expected_role in EXPECTED_DEMO_USERS:
        u = User.query.filter_by(tenant_id=tid, username=username).first()
        if u is None:
            print(f"    {username:<12} MISSING  (expected role {expected_role})")
            ok = False
            continue

        role_name = u.role.name if u.role else "(no role)"
        state = "active" if u.active else "INACTIVE"
        healthy = u.active and role_name == expected_role
        marker = "OK  " if healthy else "WARN"
        print(f"    {username:<12} {marker}  role={role_name:<14} {state}")
        if not healthy:
            ok = False
    return ok


def _check_catalogue(tid: int) -> bool:
    """Verify the demo tenant's catalogue is seeded. Returns True if
    every item meets its minimum.
    """
    print("  Catalogue:")
    ok = True
    for label, sql, minimum in EXPECTED_CATALOGUE:
        try:
            n = db.session.execute(text(sql), {"tid": tid}).scalar() or 0
        except Exception as e:
            print(f"    {label:<20} ERROR  {e}")
            ok = False
            continue
        marker = "OK  " if n >= minimum else "WARN"
        print(f"    {label:<20} {marker}  count={n} (min {minimum})")
        if n < minimum:
            ok = False
    return ok


def _check_activity(tid: int) -> None:
    """Print activity counters. Informational only - a demo tenant
    that has been used (payments posted, sessions opened) will have
    nonzero counts; a freshly seeded tenant may have zero. Neither
    is a health signal.
    """
    print("  Activity (informational):")
    for label, sql in (
        ("members", "SELECT COUNT(*) FROM members WHERE tenant_id = :tid"),
        ("savings_accounts",
         "SELECT COUNT(*) FROM savings_accounts WHERE tenant_id = :tid"),
        ("share_accounts",
         "SELECT COUNT(*) FROM share_accounts WHERE tenant_id = :tid"),
        ("cash_sessions",
         "SELECT COUNT(*) FROM cash_sessions WHERE tenant_id = :tid"),
    ):
        try:
            n = db.session.execute(text(sql), {"tid": tid}).scalar() or 0
            print(f"    {label:<20} count={n}")
        except Exception as e:
            print(f"    {label:<20} ERROR  {e}")


def _demo_report(tenant) -> bool:
    """Print the demo-tenant report. Returns True if the tenant is
    healthy (users correct, catalogue seeded).
    """
    tid = int(tenant.id)

    # Set both the contextvar and the RLS GUC. SET LOCAL is
    # transaction-scoped; since we have already issued a query (the
    # Tenant lookup), a transaction is open and the setting survives
    # for the rest of this function. No commit happens here.
    set_tenant(tenant)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))

    print()
    print(f"Demo tenant: {tenant.slug!r} (id={tid}, status={tenant.status})")

    users_ok = _check_users(tid)
    catalogue_ok = _check_catalogue(tid)
    _check_activity(tid)

    clear_tenant()
    return users_ok and catalogue_ok


# ---------------------------------------------------------------------------
# Global counts
# ---------------------------------------------------------------------------


def _global_counts() -> None:
    """Print row counts for the tables a dev needs at a glance.

    `tenants` and `audit_log` have no RLS. `roles` is platform-scoped.
    The rest are tenant-scoped: they only show meaningful numbers when
    a tenant context is set, which `main()` does before calling this.
    """
    print()
    print("Global counts (RLS-aware - tenant tables show the demo tenant's view):")
    for name in (
        "roles",
        "tenants",
        "tenant_configs",
        "users",
        "gl_accounts",
        "audit_log",
    ):
        try:
            n = db.session.execute(
                text(f"SELECT COUNT(*) FROM {name}")
            ).scalar()
            print(f"  {name}: {n}")
        except Exception as e:
            print(f"  {name}: ERROR {e}")


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def main() -> int:
    app = create_app("dev")
    with app.app_context():
        from app.platform.tenants.models import Tenant

        tenant = Tenant.query.filter_by(slug=DEMO_SLUG).first()

        if tenant is None:
            print(f"Demo tenant {DEMO_SLUG!r} not found.")
            print("Provision it with:  flask seed-demo-sacco")
            print()
            _global_counts()
            return 1

        healthy = _demo_report(tenant)
        _global_counts()

        print()
        if healthy:
            print("Demo tenant: OK")
            return 0
        print("Demo tenant: UNHEALTHY (see WARN/MISSING above)")
        return 1


if __name__ == "__main__":
    sys.exit(main())