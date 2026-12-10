"""Regulatory returns blueprint."""

from flask import Blueprint

bp = Blueprint("regulatory", __name__, url_prefix="/regulatory", template_folder="templates")
from . import routes  # noqa: E402, F401
