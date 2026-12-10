"""Tenant vocabulary -- pure tenant_member_label family (Phase C, s146).

Handles tenant_member_label(_plural), which take an explicit tenant
object and read its .edition + .config.settings to produce the tenant
word for a member. Member vs Customer per ADR-0053.

The current-tenant variants member_label(_plural) stay in
app/core/utils/member_labels.py -- they read the tenancy contextvar.
"""

from __future__ import annotations

from sacco_mis_core.editions import get_label_defaults


def tenant_member_label(tenant) -> str:
    """Return the given tenant word for a single member."""
    return _tenant_read(tenant, "member_label", 0)


def tenant_member_label_plural(tenant) -> str:
    """Plural form of tenant_member_label()."""
    return _tenant_read(tenant, "member_label_plural", 1)


def _tenant_read(tenant, key: str, default_idx: int) -> str:
    """Shared implementation for tenant_member_label[_plural].

    default_idx: 0 for singular, 1 for plural, into the edition label tuple.
    """
    edition = "sacco"
    if tenant is not None:
        edition = getattr(tenant, "edition", None) or "sacco"
    singular, plural = get_label_defaults(edition)
    fallback = (singular, plural)[default_idx]

    if tenant is None:
        return fallback
    cfg = getattr(tenant, "config", None)
    if cfg is None:
        return fallback
    settings = dict(cfg.settings or {})
    value = settings.get(key)
    if isinstance(value, str) and value.strip():
        return value
    return fallback


__all__ = ["tenant_member_label", "tenant_member_label_plural"]
