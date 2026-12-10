"""Permission constants for the Accounting module.

These string constants are declared here so that routes and services
reference them by name. They are mapped to roles in
`app/core/security/rbac.py`.

`accounting.read` is what the trial balance viewer requires. Phase 5
will add `accounting.post` for the manual journal-entry UI and
`accounting.statement` for the financial statements.
"""

ACCOUNTING_READ = "accounting.read"
ACCOUNTING_POST = "accounting.post"

# Phase 5 Part 4 — accounting periods (ADR-0044 §D11)
PERIOD_CLOSE = "period.close"
PERIOD_REOPEN = "period.reopen"


ALL = (
    ACCOUNTING_READ,
    ACCOUNTING_POST,
    PERIOD_CLOSE,
    PERIOD_REOPEN,
)
