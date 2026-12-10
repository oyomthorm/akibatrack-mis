from flask import Blueprint

bp = Blueprint(
    "api_v1",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/api_v1",
)

from . import routes  # noqa: E402, F401
