"""Service layer for the savings module.

Conventions (``docs/18_blueprint_conventions.md`` §21):
  * Services never read ``g.tenant``. They call
    ``app.core.tenancy.context.get_tenant_id()``.
  * Services ``flush()`` but do not ``commit()``. The caller owns the
    transaction boundary.
"""

from . import product_service

__all__ = ["product_service"]
