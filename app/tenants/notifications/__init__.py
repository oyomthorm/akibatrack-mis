"""Notifications package.

Exports the blueprint object and triggers the imports that the app
needs at boot:

  - `bp`: the Blueprint instance, imported by _register_blueprints().
  - `routes`: registers @bp.route handlers. Must be imported so its
    decorators fire; a blueprint with no imported routes registers
    as empty and all its endpoints 404.
  - `models`: registers the four SMS tables on the SQLAlchemy metadata
    so db.create_all() sees them in the test DB. Added in Phase 7.1
    before the blueprint existed; kept because create_all() is still
    the test-schema mechanism (conftest._reset_schema -> create_all).

Order matters: blueprint first (creates bp), then routes (registers on
bp), then models (metadata side effect). Importing routes before
blueprint would fail on `from .blueprint import bp`.
"""

from . import (
    models,  # noqa: F401
    routes,  # noqa: F401
)
from .blueprint import bp  # noqa: F401
