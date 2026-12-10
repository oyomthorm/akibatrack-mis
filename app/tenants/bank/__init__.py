"""Bank reconciliation module (Phase 5 Part 2, ADR-0042).

Structure mirrors the reports module:

  blueprint.py     — bp = Blueprint("bank", ...); no routes
  permissions.py   — BANK_RECONCILE constant
  classification.py — BankError, status enums, display labels, badges
  routes.py        — @bp.route(...) handlers
  forms.py         — WTForms
  models.py        — ORM models (BankStatementImport/Line/Reconciliation)
  services/        — importer_service, reconciliation_service
  templates/bank/  — index.html, import.html, detail.html

`__init__.py` is the single import surface. `create_app` does
`from app.tenants.bank import bp` and `app.register_blueprint(bp)`.
Importing this module also pulls in `routes` (so the @bp.route
decorators run) and the models (so `db.create_all()` sees them).
"""

from app.tenants.bank import routes  # noqa: F401 — registers @bp.route
from app.tenants.bank.blueprint import bp  # noqa: F401
from app.tenants.bank.models import (  # noqa: F401 — metadata side-effect
    BankReconciliation,
    BankStatementImport,
    BankStatementLine,
)
