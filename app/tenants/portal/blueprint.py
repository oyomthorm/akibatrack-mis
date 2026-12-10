"""Portal blueprint + per-request hooks (ADR-0050 R1.2, R3.2).

Runs BEFORE the route. Populates `current_member` from the Flask session
(or clears it if the session is stale). Runs AFTER app.before_request,
so the tenant is already resolved and `db.session.get(Member, id)` sees
the right rows (RLS).
"""

from flask import Blueprint

bp = Blueprint(
    "portal",
    __name__,
    url_prefix="/portal",
    template_folder="templates",
)


@bp.before_request
def _load_portal_session():
    from .context import load_from_session

    load_from_session()


@bp.teardown_request
def _clear_portal_context(_exc):
    from .context import clear_current_member

    clear_current_member()


@bp.context_processor
def _inject_portal_member():
    from .context import get_current_member

    return {"current_member": get_current_member()}


from . import pwa  # noqa: E402, F401
