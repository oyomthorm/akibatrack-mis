"""General ledger posting (ADR-0028).

`GLService.post()` writes a balanced journal entry.
`GLService.reverse()` writes a reversal.

The service is a *helper*, not a top-level service. It flushes but
does not commit — the caller owns the transaction boundary. Every
top-level service that moves money (`SavingsService`,
`SharesService`, `CashService`) calls `GLService.post()` inside the
same transaction as the member-visible change, then commits once at
the end. If the journal write fails, the money movement rolls back.
There is no window in which the SACCO's books and the member's
passbook disagree.

Source-kind validation (ADR-0037 §D11)
--------------------------------------
Every journal entry carries a `source_kind` identifying the service
that created it (e.g. `loans.disbursement`, `savings.deposit`). The
complete set of known kinds lives in `KNOWN_SOURCE_KINDS` below.
`post()` rejects unknown kinds with `GLError("unknown_source_kind")`
so a typo cannot leave an orphan entry that no service owns.

Add new money movements to `KNOWN_SOURCE_KINDS` when they land.
Reversals (`GLService.reverse()`) use `<kind>.reversal` and are
accepted automatically.

The `test.*` namespace (with a dot) is reserved for
`tests/integration/test_gl_entries.py`, which exercises the
validate_lines / _accounts_by_code paths without a real business
movement behind them. `test_something` (underscore) is still
rejected — that is the typo case the guard exists to catch.

The line-validation helpers at the top of this module are pure
functions and are unit-tested in `tests/unit/test_gl_posting.py`.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.extensions import db
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)

#: ADR-0037 §D11 — the complete set of source kinds the platform
#: posts. Grouped by domain. Add new kinds here when a service starts
#: posting a new movement; a typo or a forgotten registration surfaces
#: as `GLError("unknown_source_kind")` at `post()` time rather than as
#: a quiet orphan entry in `journal_entries`.
KNOWN_SOURCE_KINDS: frozenset[str] = frozenset(
    {
        # --- Savings (Phase 3) -------------------------------------------
        "savings.deposit",
        "savings.withdrawal",
        "savings.interest",
        "savings.posting",
        "savings.fee",
        "savings.transfer",
        # --- Shares (Phase 3) --------------------------------------------
        "shares.purchase",
        "shares.redemption",
        "shares.transfer",
        "shares.dividend",
        # --- Cash (Phase 3) ----------------------------------------------
        "cash.in",
        "cash.out",
        "cash.open",
        "cash.close",
        "cash.session.close.variance.short",
        "cash.session.close.variance.over",
        "cash.variance",
        "cash.transfer",
        # --- Dividends (Phase 3 / Phase 4 pre-work) ----------------------
        "dividends.declaration",
        "dividends.payment",
        # --- Loans (Phase 4) — ADR-0037 §D11 -----------------------------
        "loans.disbursement",
        "loans.repayment",
        "loans.interest",
        "loans.penalty",
        "loans.provision",
        "loans.writeoff",
        "loans.recovery",
        "loans.credit_withdrawal",
        "loans.credit_transfer",
        "loans.fee",
        # --- Bank (Phase 5 / ADR-0039) -----------------------------------
        "bank.deposit",
        "bank.withdrawal",
        "bank.reconciliation",
        "bank.interest",
        "bank.transfer",
        # --- Manual journal adjustments ----------------------------------
        "journal.adjustment",
        # --- Period close (Phase 5 Part 4 / ADR-0044) --------------------
        "period.close",
    }
)


class GLError(Exception):
    """Raised for any GL-level invariant violation."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested)
# ---------------------------------------------------------------------------


def to_amount(value) -> Decimal:
    """Coerce a value to a Decimal rounded half-up to 2 places.

    Accepts int, float, str, Decimal, or None. Rejects NaN and
    infinity. None becomes Decimal("0.00").
    """
    if value is None:
        return Decimal("0.00")
    try:
        d = Decimal(str(value))
    except Exception as exc:
        raise GLError("invalid_amount", str(value)) from exc
    if not d.is_finite():
        raise GLError("invalid_amount", str(value))
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_lines(lines: list[dict]) -> tuple[Decimal, Decimal]:
    """Validate a list of journal lines and return the totals.

    Raises ``GLError`` with a specific code on the first violation.
    Returns ``(total_debit, total_credit)`` on success.
    """
    if not isinstance(lines, list) or len(lines) < 2:
        raise GLError("insufficient_lines")

    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")

    for i, raw in enumerate(lines):
        if not isinstance(raw, dict):
            raise GLError(f"line_{i}_not_a_dict")

        code = (raw.get("code") or "").strip()
        if not code:
            raise GLError(f"line_{i}_missing_code")

        debit = to_amount(raw.get("debit"))
        credit = to_amount(raw.get("credit"))

        if debit < 0 or credit < 0:
            raise GLError(f"line_{i}_negative")
        if debit > 0 and credit > 0:
            raise GLError(f"line_{i}_both_sides")
        if debit == 0 and credit == 0:
            raise GLError(f"line_{i}_zero")

        total_debit += debit
        total_credit += credit

    if total_debit != total_credit:
        raise GLError(
            "unbalanced_entry",
            f"debits {total_debit} != credits {total_credit}",
        )
    if total_debit == 0:
        raise GLError("empty_entry")

    return total_debit, total_credit


def invert_lines(lines: list[dict]) -> list[dict]:
    """Return ``lines`` with debits and credits swapped."""
    out: list[dict] = []
    for raw in lines:
        code = (raw.get("code") or "").strip()
        debit = to_amount(raw.get("debit"))
        credit = to_amount(raw.get("credit"))
        out.append(
            {
                "code": code,
                "debit": credit,
                "credit": debit,
            }
        )
    return out


def _validate_source_kind(source_kind: str) -> None:
    """ADR-0037 §D11 — reject unknown source kinds at post time.

    A typo in `source_kind` creates a journal entry that no service
    owns; reconciling such an entry is manual. Rejecting here surfaces
    the typo at the boundary.

    Accepts `<kind>.reversal` (and nested `<kind>.reversal.reversal`)
    because `GLService.reverse()` uses that suffix.

    Accepts any `test.*` kind (with the dot) as a reserved namespace
    for `tests/integration/test_gl_entries.py`, which exercises the
    validate_lines / _accounts_by_code paths without a real business
    movement behind them. Production code never uses `test.` — a
    source_kind of `test_something` (underscore) is still rejected,
    which catches the more likely typo.
    """
    if source_kind.endswith(".reversal"):
        _validate_source_kind(source_kind[: -len(".reversal")])
        return
    if source_kind.startswith("test."):
        return
    if source_kind not in KNOWN_SOURCE_KINDS:
        raise GLError(
            "unknown_source_kind",
            f"{source_kind!r} not in KNOWN_SOURCE_KINDS — add it there if "
            f"it is a legitimate new movement",
        )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class GLService:
    @classmethod
    def post(
        cls,
        source_kind: str,
        source_id: int | None,
        posting_date: date,
        lines: list[dict],
        tenant_id: int,
        created_by_user_id: int | None = None,
    ) -> JournalEntry:
        """Write a balanced journal entry. Does not commit.

        Raises `GLError("unknown_source_kind")` if `source_kind` is not
        registered in `KNOWN_SOURCE_KINDS` (ADR-0037 §D11) — with the
        exception of the reserved `test.*` namespace.
        """
        _validate_source_kind(source_kind)
        total_debit, total_credit = validate_lines(lines)

        codes = {(l.get("code") or "").strip() for l in lines}
        accounts = cls._accounts_by_code(tenant_id, codes)

        entry = JournalEntry(
            tenant_id=int(tenant_id),
            posting_date=posting_date,
            source_kind=source_kind,
            source_id=source_id,
            total_debit=total_debit,
            total_credit=total_credit,
            created_by_user_id=(
                int(created_by_user_id) if created_by_user_id is not None else None
            ),
        )
        db.session.add(entry)
        db.session.flush()

        for raw in lines:
            code = (raw.get("code") or "").strip()
            line = JournalLine(
                tenant_id=int(tenant_id),
                account_id=accounts[code].id,
                debit=to_amount(raw.get("debit")),
                credit=to_amount(raw.get("credit")),
            )
            entry.lines.append(line)

        db.session.flush()
        return entry

    @classmethod
    def reverse(
        cls,
        entry: JournalEntry,
        posting_date: date,
        reason: str,
        actor_id: int | None = None,
    ) -> JournalEntry:
        """Create a reversal of ``entry``. Does not commit.

        The reversal posts with `source_kind = "<original>.reversal"`,
        which passes the §D11 validation via the `.reversal` suffix
        strip in `_validate_source_kind`.
        """
        if entry.reversed_by_entry_id is not None:
            raise GLError("already_reversed")
        reason = (reason or "").strip()
        if not reason:
            raise GLError("reason_required")

        original_lines = [
            {
                "code": line.account.code,
                "debit": line.debit,
                "credit": line.credit,
            }
            for line in entry.lines
        ]
        inverted = invert_lines(original_lines)

        reversal = cls.post(
            source_kind=f"{entry.source_kind}.reversal",
            source_id=entry.source_id,
            posting_date=posting_date,
            lines=inverted,
            tenant_id=entry.tenant_id,
            created_by_user_id=actor_id,
        )

        entry.reversed_by_entry_id = reversal.id
        entry.reversal_reason = reason
        db.session.add(entry)
        db.session.flush()

        return reversal

    # -- helpers --------------------------------------------------------

    @staticmethod
    def _accounts_by_code(
        tenant_id: int,
        codes: set[str],
    ) -> dict[str, GLAccount]:
        """Resolve account codes to GLAccount objects.

        Raises ``GLError("unknown_account_code")`` listing any
        codes that could not be resolved.
        """
        if not codes:
            return {}
        rows = (
            db.session.query(GLAccount)
            .filter(
                GLAccount.tenant_id == int(tenant_id),
                GLAccount.code.in_(codes),
            )
            .all()
        )
        by_code = {a.code: a for a in rows}
        missing = codes - set(by_code)
        if missing:
            raise GLError(
                "unknown_account_code",
                ", ".join(sorted(missing)),
            )
        return by_code
