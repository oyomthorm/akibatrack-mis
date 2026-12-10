"""Celery task: daily auto-erasure of exited members (ADR-0051 D11).

Runs at 03:00 KLA on the ``batch`` queue. Enumerates all tenants in a
platform-admin context, then processes each tenant in its own
``tenant_context`` so RLS scoping and the ORM tenant filter both apply.

Semantics (per ADR D11):
  status = 'exited' AND updated_at + 90 days < now()
  AND no completed erase request in member_dsr_requests

``updated_at`` is a safe-but-imperfect proxy for ``status_changed_at``
(see ADR-0051 R6): any update after exit pushes the window forward.
Erasure delay is safer than premature erasure. Future feature: add
``status_changed_at`` materialized column.

Per-member failures are logged and skipped, not raised -- one bad
member must not stall the batch. Task returns a summary dict so
operators can inspect via Celery's result backend.
"""

_AUTO_ERASE_AFTER_DAYS = 90


def auto_erase_exited_members():
    from datetime import UTC, datetime, timedelta

    from flask import current_app

    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        tenant_context,
    )
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.members.models import (
        Member,
        MemberDsrRequest,
    )
    from app.tenants.members.services.dsr_service import (
        DsrError,
        DsrService,
    )

    # Phase 1: enumerate all tenant ids in a platform-admin context.
    clear_all()
    set_platform_admin(True)
    try:
        tenant_ids = [t.id for t in db.session.query(Tenant).all()]
    finally:
        clear_all()

    cutoff = datetime.now(UTC) - timedelta(days=_AUTO_ERASE_AFTER_DAYS)
    erased = 0
    skipped = 0
    errors: list[tuple] = []

    # Phase 2: per-tenant processing under strict tenant context.
    for tid in tenant_ids:
        try:
            tenant = db.session.get(Tenant, tid)
            if tenant is None:
                continue

            with tenant_context(tenant):
                candidates = (
                    db.session.query(Member)
                    .filter(Member.status == "exited")
                    .filter(Member.updated_at < cutoff)
                    .all()
                )

                for member in candidates:
                    already = (
                        db.session.query(MemberDsrRequest)
                        .filter_by(
                            member_id=member.id,
                            request_kind="erase",
                            status="completed",
                        )
                        .count()
                    ) > 0
                    if already:
                        skipped += 1
                        continue

                    try:
                        DsrService.erase(
                            member_id=member.id,
                            actor_user_id=None,
                            reason="auto_after_90_days",
                        )
                        erased += 1
                    except DsrError as exc:
                        if exc.code == "already_erased":
                            skipped += 1
                        else:
                            db.session.rollback()
                            errors.append((member.id, exc.code, str(exc)))
                    except Exception as exc:
                        db.session.rollback()
                        errors.append((member.id, "exception", str(exc)))
        except Exception as exc:
            db.session.rollback()
            errors.append((tid, "tenant_processing", str(exc)))

    if errors:
        current_app.logger.error(
            "dsr_tasks: auto_erase done with %d error(s): %s",
            len(errors),
            errors[:10],
        )
    else:
        current_app.logger.info(
            "dsr_tasks: auto_erase complete (tenants=%d, erased=%d, skipped=%d)",
            len(tenant_ids),
            erased,
            skipped,
        )

    return {
        "tenants": len(tenant_ids),
        "erased": erased,
        "skipped": skipped,
        "errors": errors,
    }


def register(celery):
    celery.task(name="app.tasks.dsr_tasks.auto_erase_exited_members")(auto_erase_exited_members)
