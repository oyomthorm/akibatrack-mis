"""Compatibility shim. Logic + data moved to sacco_mis_core.editions (s137).

Monorepo-only wrappers current_edition() and edition_in() remain in
app.core.editions (tenancy-aware). This module re-exports both the
package-level dispatcher (get_flags, get_label_defaults) and the
tenancy wrappers for a single-import surface for monorepo code.
"""

from sacco_mis_core.editions import get_flags, get_label_defaults

from app.core.editions import current_edition, edition_in

__all__ = [
    "current_edition",
    "edition_in",
    "get_flags",
    "get_label_defaults",
]
