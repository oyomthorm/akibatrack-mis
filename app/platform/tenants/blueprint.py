from flask import Blueprint

bp = Blueprint(
    "platform_tenants",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/platform_tenants",
)

from . import routes  # noqa: E402, F401
