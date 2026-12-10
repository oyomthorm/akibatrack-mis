"""Celery task: daily data retention purges (ADR-0054).

Runs at 05:00 KLA on the ``batch`` queue. Fits the schedule gap
between anomaly batch scan (04:00) and reminder dispatch (06:00).

Calls ``RetentionService.run_all()``; each tenant's purge runs under
strict ``tenant_context`` so RLS enforces the boundary during the
DELETE. Per-tenant failures are logged and skipped — one bad tenant
does not stall the batch.

No ``as_of`` argument on the task signature: the Celery task always
uses ``date.today()`` so scheduled runs are wall-clock correct. Tests
call the service directly with an injected ``as_of`` for idempotency.
"""


def purge_expired_records():
    from flask import current_app

    from ..tenants.compliance.services.retention_service import (
        RetentionService,
    )

    result = RetentionService.run_all()

    current_app.logger.info(
        "retention_tasks: purge_expired_records complete "
        "tenants=%d sessions=%d sms_logs=%d sms_outbox=%d escrow=%d "
        "errors=%d",
        result["tenants"],
        result["sessions"],
        result["sms_logs"],
        result["sms_outbox"],
        result["escrow"],
        len(result["errors"]),
    )

    return result


def register(celery):
    celery.task(name="app.tasks.retention_tasks.purge_expired_records")(purge_expired_records)
