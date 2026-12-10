"""API v1 middleware (ADR-0050 section 4.3, corrected by R9).

Only `pagination` is implemented in Phase 8.3 commit 5. The two other
stubs remain empty by design:

  - tenant.py      : covered by app/__init__.py:_install_request_hooks
                     (resolve_tenant + SET LOCAL app.current_tenant,
                     L325-348). Per ADR-0050 R9.2 this file stays empty
                     until a future per-blueprint tenant gate is needed.
  - idempotency.py : Idempotency-Key header support for POSTs. Commit 6
                     territory (routes/members.py, routes/savings.py,
                     routes/shares.py all POST).
"""

from .idempotency import idempotent
from .pagination import paginate
from .rbac import api_require_permission

__all__ = ["api_require_permission", "idempotent", "paginate"]
