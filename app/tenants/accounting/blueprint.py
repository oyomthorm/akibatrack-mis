from flask import Blueprint

bp = Blueprint(
    "accounting",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/accounting",
)

from . import routes  # noqa: E402, F401
