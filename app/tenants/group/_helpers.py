"""Shared helpers for group route modules."""

from flask import abort

from ...core.tenancy.context import get_tenant_id


def tid() -> int:
    t = get_tenant_id()
    if t is None:
        abort(404)
    return t


def active_cycle_or_404():
    from .classification import CycleStatus
    from .models import GroupCycle

    cycle = GroupCycle.query.filter_by(tenant_id=tid(), status=CycleStatus.ACTIVE.value).first()
    if cycle is None:
        abort(404)
    return cycle
