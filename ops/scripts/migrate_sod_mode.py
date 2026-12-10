"""Retire allow_self_approval_small, seed sod_operating_mode (ADR-0058 D7).

Standalone CLI per ops/scripts/seed_governance_catalogues.py precedent.

Idempotent migration for Phase 10.3b. Reads every tenant_configs row and,
for rows that do not already have ``sod_operating_mode``, sets the mode
from the retired flag per ADR-0058 D7:

  - allow_self_approval_small == True  -> LIMITED  (preserves existing
    single-person-SACCO behavior; these tenants relied on self-approval)
  - allow_self_approval_small == False or absent  -> FULL
    (these tenants never relied on the exception; the flag defaulted
    False per ADR-0032 D4, so no behavioral change)

Then removes the ``allow_self_approval_small`` key and emits a
``sod.mode_changed`` audit row per tenant (the automatic listener
already emits a ``tenant_configs`` update row; the manual row records
the semantic intent).

Idempotency: rows with ``sod_operating_mode`` already present are
skipped (counted as ``already``, no audit row, no JSON dirty flag).

Behavior preservation: this migration does not change any tenant's
current self-approval capability. Tenants where self-approval worked
stay working (via mode=LIMITED). Tenants where it didn't stay blocked
(via mode=FULL, self-approval is refused unconditionally).

Usage:
    python ops/scripts/migrate_sod_mode.py --all
    python ops/scripts/migrate_sod_mode.py --tenant-slug=demo
    python ops/scripts/migrate_sod_mode.py --all --dry-run

Exit codes:
    0 - success (all targeted tenants processed without error)
    1 - at least one tenant errored (missing config, DB failure)
"""
import argparse
import sys

from app import create_app
from app.core.security.audit import emit_audit_event
from app.core.security.sod import SOD_FULL, SOD_LIMITED
from app.core.tenancy.context import clear_all, set_platform_admin
from app.extensions import db
from app.platform.tenants.models import Tenant, TenantConfig


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Retire the allow_self_approval_small flag and seed "
            "sod_operating_mode per ADR-0058 D7."
        ),
    )
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--tenant-slug", help="Migrate one tenant by slug.")
    grp.add_argument("--all", action="store_true",
                     help="Migrate every active/trial tenant.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Report what would happen, do not write.")
    args = parser.parse_args(argv)

    app = create_app()
    with app.app_context():
        # ADR-0058 D7: platform-admin mode required throughout.
        # `tenant_configs` has RLS enabled; the CLI must read and write
        # it across every target tenant. Keeping `set_platform_admin(True)`
        # active for the entire run makes RLS transparent. Per-row
        # `tenant_id` is set from the `TenantConfig.tenant_id` column by
        # the audit listener -- no per-tenant context needed inside the
        # loop.
        clear_all()
        set_platform_admin(True)
        try:
            if args.tenant_slug:
                tenant = Tenant.query.filter_by(
                    slug=args.tenant_slug
                ).first()
                if tenant is None:
                    print(
                        f"No tenant with slug={args.tenant_slug!r}",
                        file=sys.stderr,
                    )
                    return 1
                target_ids = [tenant.id]
            else:
                target_ids = [
                    t.id
                    for t in Tenant.query
                    .filter(Tenant.status.in_(("active", "trial")))
                    .all()
                ]

            migrated = 0
            already = 0
            errors = 0

            for tid in target_ids:
                config = (
                    db.session.query(TenantConfig)
                    .filter(TenantConfig.tenant_id == tid)
                    .one_or_none()
                )
                if config is None:
                    print(
                        f"tenant {tid}: no TenantConfig row, skipped",
                        file=sys.stderr,
                    )
                    errors += 1
                    continue

                existing = dict(config.settings or {})
                if "sod_operating_mode" in existing:
                    already += 1
                    continue

                allow_small = bool(
                    existing.get("allow_self_approval_small", False)
                )
                new_mode = SOD_LIMITED if allow_small else SOD_FULL

                if args.dry_run:
                    print(
                        f"tenant {tid}: WOULD set {new_mode} "
                        f"(was flag={allow_small})"
                    )
                    continue

                existing.pop("allow_self_approval_small", None)
                existing["sod_operating_mode"] = new_mode
                config.settings = existing

                # Flush so the auto listener writes the tenant_configs
                # update row and populates _AUDIT_LAST_HASH before our
                # manual row.
                db.session.flush()

                emit_audit_event(
                    action="sod.mode_changed",
                    entity="tenant_configs",
                    entity_id=config.id,
                    old_value={
                        "sod_operating_mode": None,
                        "allow_self_approval_small": allow_small,
                    },
                    new_value={"sod_operating_mode": new_mode},
                    tenant_id=tid,
                    actor_user_id=None,
                )
                db.session.commit()
                migrated += 1

            print(
                f"Migrated {migrated}/{len(target_ids)} tenant(s) "
                f"({already} already migrated, {errors} error(s))."
            )
            return 0 if errors == 0 else 1
        finally:
            clear_all()


if __name__ == "__main__":
    sys.exit(main())
