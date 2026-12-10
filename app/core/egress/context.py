"""Egress context resolution (ADR-0055 D5).

Reads tenant/user/task/request context at capture time. The wrapper
calls this; it does not guess. If tenant_id is None, the call is
refused with EgressContextMissing — the wrapper's first line of
defense before RLS applies.

A bootstrap path (first tenant, first user) may legitimately lack
context; unscoped() on wrapper.py handles that. Today there is no such
path — the mechanism is reserved, not exercised (D5).
"""

from __future__ import annotations

from dataclasses import dataclass

from flask import g, has_request_context

from ..tenancy.context import get_tenant_id


class EgressContextMissing(RuntimeError):
    """The wrapper was invoked with no tenant context (D5)."""


#: Reserved sentinel tenant id for bootstrap calls. Today unused; kept
#: for the future first-tenant provisioning path (D5).
SENTINEL_TENANT_ID = 0


@dataclass(frozen=True)
class EgressContext:
    tenant_id: int
    user_id: int | None
    task_id: str | None
    request_id: str | None


def resolve_context() -> EgressContext:
    """Resolve the current egress context or raise EgressContextMissing."""
    tenant_id = get_tenant_id()
    if tenant_id is None:
        raise EgressContextMissing(
            "egress wrapper invoked with no tenant context; set "
            "tenant_context() or use egress.unscoped() (ADR-0055 D5)"
        )

    user_id = None
    task_id = None
    request_id = None

    if has_request_context():
        try:
            from flask_login import current_user

            if getattr(current_user, "is_authenticated", False):
                user_id = getattr(current_user, "id", None)
        except Exception:
            # Login manager not initialized in some contexts (CLI);
            # treat as unauthenticated — matches Flask-Login behavior.
            user_id = None
        request_id = getattr(g, "request_id", None)

    try:
        from celery import current_task

        if current_task is not None:
            tid = getattr(getattr(current_task, "request", None), "id", None)
            if tid:
                task_id = tid
    except Exception:
        pass

    return EgressContext(
        tenant_id=tenant_id,
        user_id=user_id,
        task_id=task_id,
        request_id=request_id,
    )
