"""USSD gateway blueprint (ADR-0050 section 5).

Mounted at /ussd by app/__init__.py:_register_blueprints.
"""

from flask import Blueprint

bp = Blueprint("ussd", __name__)

from . import handler  # noqa: E402, F401  (import side effect: registers /handler)
