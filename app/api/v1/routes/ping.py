"""GET /ping - Phase 0 bootstrap endpoint (ADR-0050 Section 4.1).

Lives in the routes/ package as the pattern future Phase 8.3 modules
(auth.py, members.py, ...) will follow. Previously in
app/api/v1/routes.py, which was shadowed by this package -- Python
imports the package first, so routes.py's content never executed.
See ADR-0050 R8.4 and the commit that fixed /api/v1/ping reachability.
"""

from flask import jsonify

from ..blueprint import bp


@bp.route("/ping")
def ping():
    return jsonify({"status": "ok", "api": "v1"})
