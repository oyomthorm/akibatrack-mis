"""Service layer for the shares module.

Conventions (see ``docs/18_blueprint_conventions.md`` §21):
  * Services never read ``g.tenant``. They call
    ``app.core.tenancy.context.get_tenant_id()``.
  * Services ``flush()`` but do not ``commit()``. The caller owns the
    transaction boundary.
"""
