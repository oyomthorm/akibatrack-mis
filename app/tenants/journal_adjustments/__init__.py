"""Manual journal adjustments module (Phase 5 Part 3, ADR-0043).

A peer of `savings/`, `shares/`, `loans/`, `bank/`, and `reports/` —
not a sub-package of `accounting/`. Every GL-touching module is a
sibling; "has an FK to journal_entries" is not a reason to nest
inside accounting, or savings and loans would nest there too.

Structure mirrors `app/tenants/bank/` and `app/tenants/reports/`:

  blueprint.py      bp = Blueprint("journal_adjustments", ...)
  permissions.py    JOURNAL_READ / JOURNAL_PREPARE / JOURNAL_APPROVE
  classification.py JournalAdjustmentError, status enums, labels, badges
  models.py         JournalAdjustment
  forms.py          PrepareForm, RejectForm, VoidForm
  routes.py         @bp.route(...) handlers
  services/         adjustment_service (prepare/submit/approve/reject/void)
  templates/journal_adjustments/
                    index.html, new.html, detail.html

`__init__.py` is the single import surface. `create_app` does
`from app.tenants.journal_adjustments import bp` and
`app.register_blueprint(bp)`.
"""

from app.tenants.journal_adjustments import routes  # noqa: F401
from app.tenants.journal_adjustments.blueprint import bp  # noqa: F401
from app.tenants.journal_adjustments.models import (  # noqa: F401 — metadata
    JournalAdjustment,
)
