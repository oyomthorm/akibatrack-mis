"""Task package.

`celery_init_app` calls `register_all_tasks(celery)` once at bootstrap.
Each task module exports a `register(celery)` function; this file imports
them in a fixed order and calls each. Adding a new task module means
adding one import + one call line here.

Registration is explicit rather than decorator-on-import so that:
  - Task modules import cleanly outside an app context (no `current_app`
    access at import time)
  - Tasks are plain functions, callable synchronously in tests without a
    broker
  - Registration runs exactly once per process, at worker bootstrap
"""


def register_all_tasks(celery):
    """Register every task module with the given Celery instance."""
    from . import (
        anomaly_tasks,
        audit_verifier,
        dsr_tasks,
        governance_tasks,
        graduation_prompt_tasks,
        interest_tasks,
        notification_tasks,
        penalty_tasks,
        retention_tasks,
    )

    notification_tasks.register(celery)
    audit_verifier.register(celery)
    dsr_tasks.register(celery)
    governance_tasks.register(celery)
    graduation_prompt_tasks.register(celery)
    anomaly_tasks.register(celery)
    interest_tasks.register(celery)
    penalty_tasks.register(celery)
    retention_tasks.register(celery)
