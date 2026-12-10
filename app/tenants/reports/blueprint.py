"""Reports blueprint."""

from flask import Blueprint

bp = Blueprint(
    "reports",
    __name__,
    url_prefix="/reports",
    template_folder="templates",
)

from . import routes  # noqa: E402, F401  (register handlers)
