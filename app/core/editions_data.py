"""Fork-local edition data (vendored from sacco_mis_core.editions).

Lives in app.core, not app.editions, to break an import cycle.
app/editions/__init__.py imports back from app.core.editions, which imports
from here. A leaf module with zero internal imports avoids the cycle.

Pure constants and pure functions only.
"""

from __future__ import annotations

DEFAULT_EDITION = "sacco"

_ALIASES = {"hybrid": "sacco"}

FLAG_DEFAULTS_BY_EDITION: dict[str, dict[str, bool]] = {
    "sacco": {"savings": True, "shares": True, "sod": True},
    "group": {"savings": False, "shares": True, "sod": False},
    "moneylender": {"savings": False, "shares": False, "sod": True},
    "hybrid": {"savings": True, "shares": True, "sod": True},
}

_DEFAULTS = {
    "sacco": ("Member", "Members"),
    "group": ("Member", "Members"),
    "hybrid": ("Member", "Members"),
    "moneylender": ("Customer", "Customers"),
}


def _normalise(edition: str | None) -> str:
    """Map edition alias to canonical, else pass through."""
    return _ALIASES.get(edition, edition)


def edition_in_of(edition: str | None, *allowed: str) -> bool:
    """True when edition (or the default when None) is in allowed."""
    return (edition or DEFAULT_EDITION) in allowed


def get_flags(edition: str | None) -> dict[str, bool]:
    """Return feature flag defaults for an edition."""
    return FLAG_DEFAULTS_BY_EDITION.get(_normalise(edition), {})


def get_label_defaults(edition: str | None) -> dict:
    """Return member label defaults for an edition."""
    return _DEFAULTS.get(_normalise(edition), _DEFAULTS[DEFAULT_EDITION])
