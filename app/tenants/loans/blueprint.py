from flask import Blueprint

bp = Blueprint(
    "loans",
    __name__,
    url_prefix="/loans",
    template_folder="templates",
)

from . import routes  # noqa: E402, F401
