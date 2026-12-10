"""Compatibility shim. Logic + data moved to app.core.editions_data (s137).

Monorepo-only wrappers current_edition() and edition_in() remain in
app.core.editions (tenancy-aware). This module re-exports both the
package-level dispatcher (get_flags, get_label_defaults) and the
tenancy wrappers for a single-import surface for monorepo code.
"""

from app.core.editions import current_edition, edition_in
from app.core.editions_data import get_flags, get_label_defaults

__all__ = [
    "current_edition",
    "edition_in",
    "get_flags",
    "get_label_defaults",
]
