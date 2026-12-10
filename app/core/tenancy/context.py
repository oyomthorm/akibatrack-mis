"""Compatibility shim. Storage moved to sacco_mis_core.tenancy.context (s136).

Monorepo-only helper ``_coerce_tenant`` stays here because it needs
``app.extensions.db`` and the ``Tenant`` model. All ContextVar accessors
and the ``tenant_context`` manager re-export from the package.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sacco_mis_core.tenancy.context import (
    _is_platform_admin,
    _tenant,
    _tenant_id,
    clear_all,
    clear_platform_admin,
    clear_tenant,
    get_tenant,
    get_tenant_id,
    is_platform_admin,
    set_platform_admin,
    set_tenant,
    tenant_context,
)

if TYPE_CHECKING:
    pass


def _coerce_tenant(value: object):
    """Accept a Tenant model, a detached Tenant, or an int id.

    Returns a Tenant model. Domain-specific coercion -- stays in monorepo
    because it reaches into app.extensions.db.session and the Tenant model.
    """
    if isinstance(value, int):
        from app.extensions import db
        from app.platform.tenants.models import Tenant as _T

        obj = db.session.get(_T, value)
        if obj is None:
            raise ValueError(f"No Tenant with id={value!r}")
        return obj
    return value


__all__ = [
    "_coerce_tenant",
    "_is_platform_admin",
    "_tenant",
    "_tenant_id",
    "clear_all",
    "clear_platform_admin",
    "clear_tenant",
    "get_tenant",
    "get_tenant_id",
    "is_platform_admin",
    "set_platform_admin",
    "set_tenant",
    "tenant_context",
]
