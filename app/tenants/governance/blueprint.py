"""Governance blueprint (ADR-0057 D14, Phase 10.3a Session 2)."""

from flask import Blueprint

bp = Blueprint(
    "governance",
    __name__,
    url_prefix="/governance",
    template_folder="templates",
)

from . import routes  # noqa: E402, F401
