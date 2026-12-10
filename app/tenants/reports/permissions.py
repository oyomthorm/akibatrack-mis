"""Permission constants for the reports module.

Sourced from ADR-0041 §D9. Both are held by tenant_admin, manager,
accountant, auditor in Phase 5. The split exists so a future ADR can
grant view-only access to a role that should not be able to export.
"""

REPORT_VIEW = "report.view"
REPORT_EXPORT = "report.export"

PERMISSIONS = (REPORT_VIEW, REPORT_EXPORT)
