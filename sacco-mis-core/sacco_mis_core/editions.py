"""Edition helpers -- pure functions + edition data (Phase C, s137).

Dispatches on caller-supplied edition string; no tenancy coupling.
Tenant-aware wrappers current_edition() and edition_in() live in the
monorepo's app/core/editions.py and delegate the decision here.

Edition data (FLAG_DEFAULTS_BY_EDITION, _DEFAULTS) and the alias map
move with this module so shared code can consult edition defaults
without depending on the monorepo's tenant model.
"""

from __future__ import annotations


DEFAULT_EDITION = "sacco"

_ALIASES = {"hybrid": "sacco"}


FLAG_DEFAULTS_BY_EDITION: dict[str, dict[str, bool]] = {'sacco': {'savings': True, 'shares': True, 'sod': True},
 'group': {'savings': False, 'shares': True, 'sod': False},
 'moneylender': {'savings': False, 'shares': False, 'sod': True},
 'hybrid': {'savings': True, 'shares': True, 'sod': True}}


_DEFAULTS = {'sacco': ('Member', 'Members'),
 'group': ('Member', 'Members'),
 'hybrid': ('Member', 'Members'),
 'moneylender': ('Customer', 'Customers')}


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
