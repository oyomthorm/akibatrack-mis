"""Celery task: weekly graduation-prompt scan (ADR-0058 D4).

Runs Mondays 06:00 KLA on the ``batch`` queue. Enumerates live tenants in
a platform-admin context (``Tenant`` is not RLS-scoped), then inspects
each in its own ``tenant_context`` -- ``TenantConfig`` is RLS-strict and
returns nothing outside a tenant context.

For each live tenant currently in LIMITED mode whose privileged-user
count meets the default graduation trigger, emit one
``sod.graduation_ready`` audit event. Advisory only; does not flip the
mode. Operator uses ``/governance/mode/change`` to accept.

Commit semantics: this task owns its own ``db.session.commit()`` per
tenant. ``emit_audit_event`` writes a row but does not commit (see
``set_sod_mode`` docstring: "Caller commits"). This differs from
``dsr_tasks.auto_erase_exited_members``, which relies on
``DsrService.erase`` committing internally.

Per-tenant failures are logged and skipped -- one bad tenant must not
stall the batch. Task returns a summary dict.

D6 deferred: per-tenant graduation-trigger override (4, 5, 7) is not
implemented in this phase. Task always uses DEFAULT_GRADUATION_TRIGGER.
"""

_EXCLUDED_STATUSES = ("suspended", "exited")


def emit_graduation_prompts():
    from flask import current_app

    from app.core.security.audit import emit_audit_event
    from app.core.security.sod import (
        DEFAULT_GRADUATION_TRIGGER,
        SOD_LIMITED,
        current_sod_mode,
        is_graduation_eligible,
        privileged_user_count,
    )
    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        tenant_context,
    )
    from app.extensions import db
    from app.platform.tenants.models import Tenant, TenantConfig

    # Phase 1: enumerate candidate tenant ids in a platform-admin context.
    clear_all()
    set_platform_admin(True)
    try:
        rows = db.session.query(Tenant.id).filter(Tenant.status.notin_(_EXCLUDED_STATUSES)).all()
        tenant_ids = [tid for (tid,) in rows]
    finally:
        clear_all()

    emitted = 0
    skipped = 0
    errors: list[tuple] = []

    # Phase 2: per-tenant processing under strict tenant context.
    for tid in tenant_ids:
        try:
            tenant = db.session.get(Tenant, tid)
            if tenant is None:
                continue
            with tenant_context(tenant):
                if current_sod_mode(tid) != SOD_LIMITED:
                    skipped += 1
                    continue
                # is_graduation_eligible is authoritative for the gate;
                # if it ever grows beyond a count comparison, this task
                # respects it. The separate privileged_user_count call
                # gives the audit row a concrete number.
                if not is_graduation_eligible(tid):
                    skipped += 1
                    continue

                config = (
                    db.session.query(TenantConfig)
                    .filter(TenantConfig.tenant_id == tid)
                    .one_or_none()
                )
                if config is None:
                    # Unmanageable tenant; set_sod_mode would refuse it.
                    skipped += 1
                    continue

                emit_audit_event(
                    action="sod.graduation_ready",
                    entity="tenant_configs",
                    entity_id=config.id,
                    old_value=None,
                    new_value={
                        "privileged_user_count": privileged_user_count(tid),
                        "trigger": DEFAULT_GRADUATION_TRIGGER,
                    },
                    tenant_id=tid,
                    actor_user_id=None,
                )
                db.session.commit()
                emitted += 1
        except Exception as exc:
            db.session.rollback()
            errors.append((tid, "tenant_processing", str(exc)))

    if errors:
        current_app.logger.error(
            "graduation_prompt_tasks: scan done with %d error(s): %s",
            len(errors),
            errors[:10],
        )
    else:
        current_app.logger.info(
            "graduation_prompt_tasks: scan complete " "(tenants=%d, emitted=%d, skipped=%d)",
            len(tenant_ids),
            emitted,
            skipped,
        )

    return {
        "tenants": len(tenant_ids),
        "emitted": emitted,
        "skipped": skipped,
        "errors": errors,
    }


def register(celery):
    celery.task(
        name="app.tasks.graduation_prompt_tasks.emit_graduation_prompts",
    )(emit_graduation_prompts)
