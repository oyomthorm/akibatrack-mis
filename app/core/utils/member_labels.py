"""Tenant vocabulary for a single member -- Member vs Customer (ADR-0053).

Compatibility shim. The tenant_member_label family moved to
sacco_mis_core.member_labels (s146). The current-tenant variants
member_label(_plural) stay here -- they read the tenancy contextvar.
"""

from __future__ import annotations

from sacco_mis_core.member_labels import (
    tenant_member_label,
    tenant_member_label_plural,
)

from app.core.editions import current_edition
from app.editions import get_label_defaults


def _settings() -> dict:
    """Return the current tenant settings dict, or empty when none."""
    from app.core.tenancy.context import get_tenant

    t = get_tenant()
    if t is None:
        return {}
    cfg = getattr(t, "config", None)
    if cfg is None:
        return {}
    return dict(cfg.settings or {})


def _read(key: str, fallback: str) -> str:
    """Read settings[key]; treat blank or non-string as unset."""
    value = _settings().get(key)
    if isinstance(value, str) and value.strip():
        return value
    return fallback


def member_label() -> str:
    """The tenant word for a single member."""
    singular, _ = get_label_defaults(current_edition())
    return _read("member_label", singular)


def member_label_plural() -> str:
    """The tenant word for members (plural)."""
    _, plural = get_label_defaults(current_edition())
    return _read("member_label_plural", plural)


__all__ = [
    "member_label",
    "member_label_plural",
    "tenant_member_label",
    "tenant_member_label_plural",
]
