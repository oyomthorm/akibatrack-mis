"""Blueprint for the savings module.

Routes are attached in Part 2b. The blueprint exists here so that
``app/__init__.py`` can register it and so tests can import it before
the routes module lands.

When 2b adds ``routes.py``, add at the foot of this file:

    from . import routes  # noqa: F401  (registers the views)
"""

from flask import Blueprint

bp = Blueprint(
    "savings",
    __name__,
    url_prefix="/savings",
    template_folder="templates",
)


from . import routes  # noqa: E402, F401  (registers the views)
