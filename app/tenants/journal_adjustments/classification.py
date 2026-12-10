"""Journal-adjustment classification (Phase 5 Part 3, ADR-0043).

Same role as `app/tenants/bank/classification.py` — one file that
holds every magic string the module interprets or displays. Change a
status name or badge colour once, here.

`JournalAdjustmentError` is independent (extends `Exception` with a
`code` attribute) — consistent with `GLError`, `BankImportError`,
`ReconciliationError`, and every other module-local error in the
codebase. It does NOT subclass `BankError`; bank and
journal_adjustments are peers, not parent/child.
"""


class JournalAdjustmentError(Exception):
    """Raised for any adjustment invariant violation.

    `code` is one of:

        not_found              — adjustment_id is missing or wrong tenant
        invalid_transition     — status machine refused the move
        self_approval          — approver is the preparer
        empty_lines            — lines array is empty
        malformed_lines        — a line dict is missing keys or has bad types
        unbalanced             — sum(debit) != sum(credit)
        zero_total             — sum(debit) == sum(credit) == 0
        reference_exists       — another adjustment in this tenant has the ref
        no_journal_entry       — void() on a posted row with no entry id
    """

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {message}" if message else code)


# ---------------------------------------------------------------------------
# Status enum — values the CHECK constraint permits
# ---------------------------------------------------------------------------

ADJUSTMENT_STATUSES = frozenset({"draft", "pending_approval", "posted", "rejected", "voided"})


# ---------------------------------------------------------------------------
# Transition map — maker-checker state machine. Enforced by
# adjustment_service._require_transition(). Any move not in this map
# raises JournalAdjustmentError("invalid_transition").
# ---------------------------------------------------------------------------

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"pending_approval"}),
    "pending_approval": frozenset({"posted", "rejected"}),
    "posted": frozenset({"voided"}),
    "rejected": frozenset(),  # terminal
    "voided": frozenset(),  # terminal
}


# ---------------------------------------------------------------------------
# Display labels and badges
# ---------------------------------------------------------------------------

STATUS_LABELS = {
    "draft": "Draft",
    "pending_approval": "Pending approval",
    "posted": "Posted",
    "rejected": "Rejected",
    "voided": "Voided",
}

STATUS_BADGES = {
    "draft": "bg-secondary",
    "pending_approval": "bg-warning text-dark",
    "posted": "bg-success",
    "rejected": "bg-danger",
    "voided": "bg-dark",
}
