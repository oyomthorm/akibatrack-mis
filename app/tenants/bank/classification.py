"""Bank module classification constants (Phase 5 Part 2, ADR-0042).

Parallel to `app/tenants/reports/classification.py` — one file that
holds every magic string the module interprets or displays. Services
that set a status, routes that display one, and templates that colour
one all pull from here. Change a status name or a badge colour once.

Column-detection aliases (`DATE_ALIASES`, etc.) and tolerances
(`MATCH_TOLERANCE`, `DATE_TOLERANCE_DAYS`) deliberately stay in the
service that owns them — they are importer/reconciliation internals,
not cross-module classification.
"""

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class BankError(Exception):
    """Base error for the bank module.

    `code` is the short machine-readable identifier the route flashes
    to the user (e.g. `duplicate_file`, `balance_discontinuity`,
    `already_matched`). The full message (when supplied) is appended
    after the code in `str(exc)` for logs.

    `BankImportError` and `ReconciliationError` in the two services
    subclass this, so a route can catch `BankError` and handle every
    failure mode uniformly.
    """

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {message}" if message else code)


# ---------------------------------------------------------------------------
# Status enums — what values the DB check constraints allow
# ---------------------------------------------------------------------------

IMPORT_STATUSES = frozenset({"pending", "imported", "failed", "reconciled"})

MATCH_STATUSES = frozenset(
    {
        "unmatched",
        "auto_matched",
        "manual_matched",
        "excluded",
        "voided",
    }
)

RECONCILIATION_STATUSES = frozenset({"in_progress", "completed", "voided"})


# ---------------------------------------------------------------------------
# Display labels — templates use these to render human-readable text
# from the raw status strings. Missing keys fall back to the raw
# status; the .get(...) call in the template carries that.
# ---------------------------------------------------------------------------

IMPORT_STATUS_LABELS = {
    "pending": "Pending",
    "imported": "Imported",
    "failed": "Failed",
    "reconciled": "Reconciled",
}

MATCH_STATUS_LABELS = {
    "unmatched": "Unmatched",
    "auto_matched": "Auto-matched",
    "manual_matched": "Manually matched",
    "excluded": "Excluded",
    "voided": "Voided",
}

RECONCILIATION_STATUS_LABELS = {
    "in_progress": "In progress",
    "completed": "Completed",
    "voided": "Voided",
}


# ---------------------------------------------------------------------------
# Bootstrap 5 badge classes — templates colour the status pill from
# these. Change the mapping here to restyle every status pill on every
# bank page.
# ---------------------------------------------------------------------------

IMPORT_STATUS_BADGES = {
    "pending": "bg-warning text-dark",
    "imported": "bg-info text-dark",
    "failed": "bg-danger",
    "reconciled": "bg-success",
}

MATCH_STATUS_BADGES = {
    "unmatched": "bg-warning text-dark",
    "auto_matched": "bg-success",
    "manual_matched": "bg-success",
    "excluded": "bg-secondary",
    "voided": "bg-secondary",
}

RECONCILIATION_STATUS_BADGES = {
    "in_progress": "bg-warning text-dark",
    "completed": "bg-success",
    "voided": "bg-secondary",
}
