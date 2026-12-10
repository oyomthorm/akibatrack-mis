"""Group Edition (VSLA) tenant module.

Distinct from the SACCO edition: no GL, cashbox is source of truth,
cycle-based operations. See ADR-0047.

Public API:
    from app.tenants.group import bp  # Flask blueprint at /group/
"""

from .blueprint import bp  # noqa: F401
