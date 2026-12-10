"""
Flask extension objects and Celery factory.

Extensions are instantiated here and bound to the app in
`create_app()`. This module also registers one process-wide event
listener that must be set up exactly once:

  - `after_begin` on the SQLAlchemy scoped session, to re-issue
    `SET LOCAL app.current_tenant` on every new transaction
    (`SET LOCAL` is transaction-scoped; commits reset it).

The listener is registered at import time. Registering it inside
`create_app()` caused Flask CLI commands (e.g. `flask db current`) to
leave a stale app context on the stack at exit — see the note in
`app/__init__.py`.
"""

import os

from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_login import LoginManager
from flask_mail import Mail
from flask_migrate import Migrate
from flask_wtf import CSRFProtect
from sacco_mis_core.db import db

from .core.security.limiter import key_func as _limiter_key_func

limiter = Limiter(
    key_func=_limiter_key_func,
    default_limits=["1000/hour"],
)

# ---------------------------------------------------------------------------
# Extension singletons
# ---------------------------------------------------------------------------

migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
jwt = JWTManager()
mail = Mail()

# Reuse the key function defined in core.security.limiter. That module
# reads the current tenant from the contextvar and falls back to the
# remote address.
limiter = Limiter(
    key_func=_limiter_key_func,
    default_limits=["1000/hour"],
)


# ---------------------------------------------------------------------------
# Celery factory
# ---------------------------------------------------------------------------


def celery_init_app(app):
    """Register Celery with the Flask app.

    Skipped in three cases:
      - Under the Flask CLI (`FLASK_RUN_FROM_CLI=true`), because the
        CLI pushes its own app context and Celery's `ContextTask`
        wrapper interferes with it.
      - In tests (`FLASK_ENV=test`), because tests don't use Celery
        and initializing it can hang on an unreachable broker.
      - When `CELERY_ENABLED=false` is set explicitly (a kill switch).
    """
    if (
        os.getenv("FLASK_RUN_FROM_CLI") == "true"
        or app.config.get("TESTING", False)
        or os.getenv("CELERY_ENABLED", "true").lower() == "false"
    ):
        return None

    from celery import Celery
    from celery.schedules import crontab

    celery = Celery(
        app.name,
        broker=app.config["CELERY_BROKER_URL"],
        backend=app.config["CELERY_RESULT_BACKEND"],
    )
    celery.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone=app.config.get("TIMEZONE", "Africa/Kampala"),
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_default_queue="default",
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "socket_connect_timeout": 5,
            "socket_timeout": 5,
            "retry_on_timeout": False,
        },
        redis_socket_connect_timeout=5,
        redis_socket_timeout=5,
        redis_retry_on_timeout=False,
        task_routes={
            "app.tasks.notification_tasks.*": {"queue": "notify"},
            "app.tasks.report_tasks.*": {"queue": "reports"},
            "app.tasks.reconciliation_tasks.*": {"queue": "payments"},
            "app.tasks.interest_tasks.*": {"queue": "batch"},
            "app.tasks.penalty_tasks.*": {"queue": "batch"},
            "app.tasks.reminder_tasks.*": {"queue": "batch"},
            "app.tasks.partition_tasks.*": {"queue": "batch"},
            "app.tasks.retention_tasks.*": {"queue": "batch"},
            "app.tasks.audit_verifier.*": {"queue": "batch"},
            "app.tasks.group_tasks.*": {"queue": "batch"},
        },
        # Phase 7.3: poller scans sms_outbox every 60s for due rows.
        # Runs cross-tenant (iterates per-tenant under the hood; see
        # notification_tasks.dispatch_due_sms). Requires `celery beat`
        # to be running alongside a `notify` queue worker.
        beat_schedule={
            "dispatch-due-sms": {
                "task": "app.tasks.notification_tasks.dispatch_due_sms",
                "schedule": 60.0,
                "options": {"queue": "notify"},
            },
            # Phase 7.4b.2: daily scan at 06:00 KLA for meetings scheduled
            # tomorrow. Enqueues rows; the 60s poller above dispatches them.
            "dispatch-meeting-reminders": {
                "task": ("app.tasks.notification_tasks.dispatch_meeting_reminders"),
                "schedule": crontab(hour=6, minute=0),
                "options": {"queue": "notify"},
            },
            # T13: daily global audit chain verification.
            # Logs ERROR on break; alerting is deferred to the
            # anomaly-detection deliverable.
            "verify-audit-chain": {
                "task": "app.tasks.audit_verifier.verify_audit_chain",
                "schedule": crontab(hour=2, minute=0),
                "options": {"queue": "batch"},
            },
            "auto-erase-exited-members": {
                "task": "app.tasks.dsr_tasks.auto_erase_exited_members",
                "schedule": crontab(hour=3, minute=0),
                "options": {"queue": "batch"},
            },
            "graduation-prompt-weekly": {
                "task": "app.tasks.graduation_prompt_tasks.emit_graduation_prompts",
                "schedule": crontab(hour=6, minute=0, day_of_week=1),
                "options": {"queue": "batch"},
            },
            "anomaly-batch-scan": {
                "task": "app.tasks.anomaly_tasks.batch_scan_all_tenants",
                "schedule": crontab(hour=4, minute=0),
                "options": {"queue": "batch"},
            },
            "anomaly-daily-digest": {
                "task": "app.tasks.anomaly_tasks.daily_digest",
                "schedule": crontab(hour=7, minute=0),
                "options": {"queue": "batch"},
            },
            # ADR-0054: daily ceiling-class purges (sessions,
            # SMS logs, expired escrow). Floor classes (accounts,
            # GL, audit log) are not purged.
            "purge-expired-records": {
                "task": "app.tasks.retention_tasks.purge_expired_records",
                "schedule": crontab(hour=5, minute=0),
                "options": {"queue": "batch"},
            },
            # ADR-0053 D9: daily loan interest accrual at 01:00 KLA.
            "accrue-interest-daily": {
                "task": "app.tasks.interest_tasks.accrue_interest_all_tenants",
                "schedule": crontab(hour=1, minute=0),
                "options": {"queue": "batch"},
            },
            # ADR-0053 D9: daily penalty accrual at 01:30 KLA.
            "apply-penalties-daily": {
                "task": "app.tasks.penalty_tasks.apply_penalties_all_tenants",
                "schedule": crontab(hour=1, minute=30),
                "options": {"queue": "batch"},
            },
            # ADR-0057 D6: weekly governance term expiry scan
            # at Sunday 08:00 KLA on the batch queue.
            "governance-term-expiry": {
                "task": "app.tasks.governance_tasks.expire_governance_terms_all_tenants",
                "schedule": crontab(day_of_week="sun", hour=8, minute=0),
                "options": {"queue": "batch"},
            },
        },
    )

    celery.Task = _make_context_task(app, celery)
    app.extensions["celery"] = celery

    from .tasks import register_all_tasks

    register_all_tasks(celery)
    return celery


def _make_context_task(app, celery):
    """Build a Task base class that pushes an app context and restores
    tenant context (via the __tenant_id__ kwarg) around each task body.

    Module-level so tests can exercise the tenant-restore behavior on a
    throwaway Celery instance. See ADR-0048 §R1.
    """

    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            tenant_id = kwargs.pop("__tenant_id__", None)
            with app.app_context():
                try:
                    if tenant_id:
                        from .core.tenancy.context import set_tenant
                        from .extensions import db
                        from .platform.tenants.models import Tenant

                        set_tenant(db.session.get(Tenant, int(tenant_id)))
                    return self.run(*args, **kwargs)
                finally:
                    from .core.tenancy.context import clear_all

                    clear_all()

    return ContextTask


__all__ = [
    "celery_init_app",
    "csrf",
    "db",
    "jwt",
    "limiter",
    "login_manager",
    "mail",
    "migrate",
]
