"""Blueprint for the cash module.

Routes are attached in Part 7d. The blueprint exists here so that
``app/__init__.py`` can register it and so tests can import it before
the routes module lands.

When Part 7d adds ``routes.py``, add at the foot of this file:

    from . import routes  # noqa: F401  (registers the views)
"""

from flask import Blueprint

bp = Blueprint(
    "cash",
    __name__,
    url_prefix="/cash",
    template_folder="templates",
)

from . import routes  # noqa: E402, F401  (registers the views)
