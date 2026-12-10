"""
Platform Admin blueprint.

Routes for the SaaS operator console. All routes require the
`platform_admin` role; see ``permissions.py`` and ADR-0017.

The blueprint is registered in ``app/__init__.py`` with
``url_prefix="/platform/admin"``.

Static assets are namespaced under ``/static/platform-admin`` so they
cannot collide with any other blueprint.
"""

from flask import Blueprint

bp = Blueprint(
    "platform_admin",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/platform-admin",
)

# Imported LAST, after `bp` is fully defined.
from . import routes  # noqa: E402, F401
