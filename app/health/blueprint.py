from flask import Blueprint

bp = Blueprint(
    "health",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/health",
)

from . import routes  # noqa: E402, F401
