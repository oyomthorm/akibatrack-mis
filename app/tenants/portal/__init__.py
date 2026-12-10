"""Member portal (Phase 8.1, ADR-0050 section 3).

Structure mirrors bank/:
  blueprint.py   — bp = Blueprint("portal", ...); before_request hooks
  context.py     — current_member ContextVar + session helpers
  decorators.py  — @portal_login_required
  forms.py       — WTForms for login + verify
  routes.py      — /login, /verify, /logout, /
  templates/portal/  — base.html, login.html, verify.html, dashboard.html

`__init__.py` re-exports `bp` and imports `routes` so @bp.route decorators
run at app startup. `create_app` does `from app.tenants.portal import bp`
and `app.register_blueprint(bp)` (url_prefix on the bp, not the call).
"""

from . import (
    api,  # noqa: F401 — registers /api/* routes
    routes,  # noqa: F401 — registers @bp.route
)
from .blueprint import bp  # noqa: F401
