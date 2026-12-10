"""Compatibility shim. Moved to sacco_mis_core.validators (s140)."""

from sacco_mis_core.validators import (
    NIN_RE,
    UG_PHONE_RE,
    is_valid_nin,
    is_valid_slug,
    is_valid_ug_phone,
    normalize_phone,
)

__all__ = [
    "NIN_RE",
    "UG_PHONE_RE",
    "is_valid_nin",
    "is_valid_slug",
    "is_valid_ug_phone",
    "normalize_phone",
]
