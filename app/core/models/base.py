"""Compatibility shim. Moved to sacco_mis_core.models.base (s143, ADR-0062).

Base, the three mixins, and the three event-listener functions are
re-exported. The listeners register when sacco_mis_core.models.base
is imported; re-exporting them here preserves behavior.
"""

from sacco_mis_core.models.base import (
    Base,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    _apply_rls_before_cursor_execute,
    _filter_by_tenant,
    _stamp_tenant_id,
)

__all__ = [
    "Base",
    "SoftDeleteMixin",
    "TenantMixin",
    "TimestampMixin",
    "_apply_rls_before_cursor_execute",
    "_filter_by_tenant",
    "_stamp_tenant_id",
]
