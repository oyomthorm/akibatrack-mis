"""Features blueprint — tenant feature flags UI."""

from flask import Blueprint

bp = Blueprint(
    "features",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/features",
)

from . import routes  # noqa: E402, F401
