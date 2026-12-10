"""Seed governance catalogues for one tenant or all tenants.

Standalone script per ops/scripts/seed_all_flags.py precedent.
Not a Flask CLI command because it is an operator-only backfill tool
for pre-10.3a tenants; new tenants get catalogues at provisioning time
(see _seed_default_governance_catalogues in app/core/tenancy/provisioning.py).

Usage:
    python ops/scripts/seed_governance_catalogues.py --tenant-slug=demo
    python ops/scripts/seed_governance_catalogues.py --all

Exit codes:
    0 - success (all targeted tenants seeded)
    1 - framework or per-tenant error (at least one tenant failed)
    2 - usage error (neither --tenant-slug nor --all supplied)
"""
import argparse
import sys

from app import create_app
from app.core.tenancy.context import clear_all, set_platform_admin
from app.core.tenancy.provisioning import (
    _seed_default_governance_catalogues,
)
from app.extensions import db
from app.platform.tenants.models import Tenant


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Seed governance catalogues for one or all tenants.",
    )
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument(
        "--tenant-slug",
        help="Seed catalogues for a single tenant (by slug).",
    )
    grp.add_argument(
        "--all",
        action="store_true",
        help="Seed catalogues for every active/trial tenant.",
    )
    args = parser.parse_args(argv)

    app = create_app()
    with app.app_context():
        if args.tenant_slug:
            tenant = (
                Tenant.query.filter_by(slug=args.tenant_slug).first()
            )
            if tenant is None:
                print(
                    f"No tenant with slug={args.tenant_slug!r}",
                    file=sys.stderr,
                )
                return 1
            target_ids = [tenant.id]
        else:
            clear_all()
            set_platform_admin(True)
            try:
                target_ids = [
                    t.id
                    for t in Tenant.query
                    .filter(Tenant.status.in_(("active", "trial")))
                    .all()
                ]
            finally:
                clear_all()

        processed = 0
        failures = 0
        for tid in target_ids:
            try:
                _seed_default_governance_catalogues(tid)
                db.session.commit()
                processed += 1
            except Exception as exc:
                db.session.rollback()
                failures += 1
                print(
                    f"Tenant {tid}: {exc!r}", file=sys.stderr,
                )

        print(
            f"Seeded governance catalogues for "
            f"{processed}/{len(target_ids)} tenant(s).",
        )
        return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())