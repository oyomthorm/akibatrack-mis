"""Request-scoped tenancy context (Phase C extraction, s136).

Two ContextVars:

- tenant object + its id snapshot (duck-typed; any object with __dict__)
- platform-admin boolean

This module knows nothing about the Tenant model or SQLAlchemy session.
Callers needing model coercion call app.core.tenancy.context._coerce_tenant.

See ADR-0002 (tenant filter), ADR-0016 (after_begin listener), ADR-0018
(platform-admin RLS bypass).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any


_tenant: ContextVar[Any | None] = ContextVar("current_tenant", default=None)
_tenant_id: ContextVar[int | None] = ContextVar("current_tenant_id", default=None)
_is_platform_admin: ContextVar[bool] = ContextVar("is_platform_admin", default=False)


def set_tenant(tenant: Any | None) -> None:
    """Set current tenant. Object must expose __dict__["id"] when non-None."""
    _tenant.set(tenant)
    if tenant is None:
        _tenant_id.set(None)
    else:
        _tenant_id.set(tenant.__dict__.get("id"))


def get_tenant() -> Any | None:
    """Return current tenant, or None."""
    return _tenant.get()


def get_tenant_id() -> int | None:
    """Return snapshot id. Avoids lazy load (see ADR-0002/0016)."""
    return _tenant_id.get()


def clear_tenant() -> None:
    """Clear tenant contextvars."""
    _tenant.set(None)
    _tenant_id.set(None)


def set_platform_admin(flag: bool) -> None:
    """Set platform-admin flag (ADR-0018)."""
    _is_platform_admin.set(bool(flag))


def is_platform_admin() -> bool:
    """True when current context is platform-admin."""
    return _is_platform_admin.get()


def clear_platform_admin() -> None:
    """Clear platform-admin flag."""
    _is_platform_admin.set(False)


def clear_all() -> None:
    """Clear both tenant and platform-admin."""
    clear_tenant()
    clear_platform_admin()


@contextmanager
def tenant_context(tenant: Any | None):
    """Context manager: set both contextvars and restore on exit."""
    token_t = _tenant.set(tenant)
    token_i = _tenant_id.set(None if tenant is None else tenant.__dict__.get("id"))
    try:
        yield tenant
    finally:
        _tenant.reset(token_t)
        _tenant_id.reset(token_i)
