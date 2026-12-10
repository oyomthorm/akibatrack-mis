from flask import Blueprint

bp = Blueprint(
    "onboarding",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/onboarding",
)

from . import routes  # noqa: E402, F401
