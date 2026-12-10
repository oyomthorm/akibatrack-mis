"""Service layer for the cash module.

Conventions (see ``docs/18_blueprint_conventions.md`` §21):
  * Services never read ``g.tenant``. They call
    ``app.core.tenancy.context.get_tenant_id()``.
  * Services ``flush()`` but do not ``commit()``. The caller owns the
    transaction boundary.
"""

"""Service layer for the cash module."""

from . import (
    movement_service,  # noqa: F401
    session_service,  # noqa: F401
)
