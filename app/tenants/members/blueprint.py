"""Blueprint definition for the Members module.

Per docs/18_blueprint_conventions.md:
  - This file defines `bp`.
  - `routes` is imported at the BOTTOM, after `bp` exists.
"""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint(
    "members",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/members",
    url_prefix="/members",
)


from . import routes  # noqa: E402,F401
