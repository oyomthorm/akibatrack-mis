from flask import Blueprint

bp = Blueprint(
    "audit",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/audit",
)

from . import routes  # noqa: E402, F401
