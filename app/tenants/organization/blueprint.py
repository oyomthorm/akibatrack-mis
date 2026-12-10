"""Organization blueprint — branches CRUD."""

from flask import Blueprint

bp = Blueprint(
    "organization",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/organization",
)

from . import routes  # noqa: E402, F401
