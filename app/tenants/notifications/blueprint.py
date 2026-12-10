"""Notifications blueprint (Phase 7.4c).

Registered by _register_blueprints() in app/__init__.py under
/notifications. Hosts three admin pages: delivery log, usage
dashboard, per-member preferences.
"""

from flask import Blueprint

bp = Blueprint(
    "notifications",
    __name__,
    template_folder="templates",
)
