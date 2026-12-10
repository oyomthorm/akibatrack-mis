"""Compatibility shim. Moved to app.core.editions_data in Phase C (s135)."""

from app.core.editions_data import DEFAULT_EDITION, edition_in_of

from .tenancy.context import get_tenant


def current_edition() -> str:
    """Return edition of current tenant, or "sacco" if none."""
    t = get_tenant()
    if t is None:
        return DEFAULT_EDITION
    return getattr(t, "edition", None) or DEFAULT_EDITION


def edition_in(*editions: str) -> bool:
    """True when current tenant edition is in the given set."""
    return edition_in_of(current_edition(), *editions)


__all__ = ["DEFAULT_EDITION", "current_edition", "edition_in", "edition_in_of"]
