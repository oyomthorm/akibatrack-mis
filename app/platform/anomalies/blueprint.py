"""Blueprint for the platform anomaly dashboard (ADR-0052 D6).

Follows the platform-tenants convention: no url_prefix in the Blueprint;
registered with prefix in _register_blueprints. This makes the blueprint
identity consistent with its siblings and keeps the prefix editable at
one place.

Must be listed in `_TENANTLESS_BLUEPRINTS` in app/__init__.py, otherwise
the _before gate 404s every request (platform routes have no tenant
context).
"""

from flask import Blueprint

bp = Blueprint(
    "platform_anomalies",
    __name__,
    template_folder="templates",
)


from . import routes  # noqa: E402,F401
