"""Blueprint for the anomaly detection dashboard (ADR-0052 D6, D7).

Convention mirrors `app/tenants/members/blueprint.py`:
  - `bp` is defined here.
  - `routes` is imported at the BOTTOM, after `bp` exists.

URL prefix `/admin/anomalies` per D6. Routes:
  GET  /                        dashboard (list + filters)
  GET  /<int:alert_id>          detail + action forms
  POST /<int:alert_id>/acknowledge
  POST /<int:alert_id>/resolve
  POST /<int:alert_id>/false-positive
"""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint(
    "anomalies",
    __name__,
    template_folder="templates",
    url_prefix="/admin/anomalies",
)


from . import routes  # noqa: E402,F401
