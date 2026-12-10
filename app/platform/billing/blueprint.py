from flask import Blueprint

bp = Blueprint(
    "billing",
    __name__,
    url_prefix="/platform/billing",
    template_folder="templates",
)

from . import routes  # noqa: E402,F401
