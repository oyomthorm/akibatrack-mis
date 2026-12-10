"""Accessor for the process-wide Celery instance.

The Celery app is constructed by `celery_init_app` in `app/extensions.py`
and stored in `app.extensions["celery"]` per Flask convention. Code that
wants to enqueue tasks calls `get_celery()`.

Task *registration* does NOT use this module. Task modules export a
`register(celery)` function; `celery_init_app` calls them after building
the instance. See ADR-0048 §R1 for why the module-level accessor pattern
was replaced.

Under the Flask CLI, in tests, or when `CELERY_ENABLED=false`,
`get_celery()` returns None and enqueue calls should be guarded.
"""

from flask import current_app


def get_celery():
    """Return the initialized Celery instance, or None if disabled.

    None under the Flask CLI, in tests, and when CELERY_ENABLED=false.
    Callers that enqueue work must guard: `celery = get_celery(); if
    celery is not None: celery.send_task(...)`.
    """
    return current_app.extensions.get("celery")
