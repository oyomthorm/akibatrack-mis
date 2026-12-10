"""API v1 route modules.

Each module defines its routes by decorating endpoints on the shared
`bp` blueprint (imported from `..blueprint`). Importing the module
below triggers its decorators; do not remove an import even if the
module appears unused.

Phase 8.3 adds: auth, members, shares, loans, group, reports.
"""

from . import (
    auth,  # noqa: F401  (import side effect: registers /auth/*)
    loans,  # noqa: F401  (import side effect: registers /loans)
    members,  # noqa: F401  (import side effect: registers /members)
    ping,  # noqa: F401  (import side effect: registers /ping)
    reports,  # noqa: F401  (import side effect: registers /reports)
    shares,  # noqa: F401  (import side effect: registers /shares)
)
