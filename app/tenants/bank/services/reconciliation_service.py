"""Bank reconciliation matching (Phase 5 Part 2, ADR-0042).

Auto-match joins a statement line to a journal entry by the bank's
GL account. The direction convention is:

    statement credit (money in)  ↔  journal-entry's bank-GL debit
    statement debit  (money out) ↔  journal-entry's bank-GL credit

because the bank is an asset from the SACCO's perspective: more
money in the bank = debit to the bank GL; less = credit.

# ASSUMPTIONS — the two tables this module reads via raw SQL are
# outside `app/tenants/bank/`. Confirmed against the live schema on
# 2026-10-20:
#
#   journal_entries(id, tenant_id, posting_date, source_kind, ...)
#       `posting_date` is DATE, not TIMESTAMPTZ. No `::date` cast
#       needed (or used) — `posting_date BETWEEN :start AND :end`
#       works directly.
#
#   journal_lines(id, tenant_id, entry_id, account_id, debit, credit)
#       FK is `entry_id` (not `journal_entry_id`); account column is
#       `account_id` (not `account_code`).
#
# If those drift, `_columns_present()` raises
# `ReconciliationError("schema_mismatch", ...)` with the exact
# column names, so you don't have to read a psycopg traceback.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.extensions import db
from app.tenants.accounting.models import BankAccount
from app.tenants.bank.models import (
    BankReconciliation,
    BankStatementImport,
    BankStatementLine,
)

#: Tolerance on amount comparison. One cent.
_MATCH_TOLERANCE = Decimal("0.01")

#: Date tolerance in either direction — a journal entry posted
#: 1 day before or after the statement date still matches (the
#: bank's date is when the money cleared; the GL's date is when
#: the SACCO's system recorded it — usually within 1 business day).
_DATE_TOLERANCE_DAYS = 1


# Deferred import: potential circular dependency with classification module
from app.tenants.bank.classification import BankError  # noqa: E402


class ReconciliationError(BankError):
    """Raised for any reconciliation invariant violation.

    Subclass of `BankError` so routes can catch the whole module's
    errors uniformly. `code` is one of: `not_found`, `already_matched`,
    `wrong_tenant`, `no_bank_gl`, `invalid_status`, `schema_mismatch`.
    """


def _columns_present(table: str, columns: tuple[str, ...]) -> None:
    """Raise `ReconciliationError("schema_mismatch", ...)` naming the
    first missing column. Cheap — one `information_schema` read.

    Guarded by the module's `# ASSUMPTIONS:` block at the top. If the
    underlying schema drifts, this fails fast with a nameable error
    instead of a truncated psycopg traceback mid-query.
    """
    rows = (
        db.session.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        )
        .scalars()
        .all()
    )
    present = set(rows)
    for col in columns:
        if col not in present:
            raise ReconciliationError(
                "schema_mismatch",
                f"table {table!r} has no column {col!r}; " f"present: {sorted(present)}",
            )


def _bank_gl_account_id(tenant_id: int, bank_account_id: int) -> int:
    """Resolve the GL account a bank account posts to.

    Confirmed: `bank_accounts.gl_account_id` is the FK to
    `gl_accounts.id`.
    """
    _columns_present("bank_accounts", ("id", "tenant_id", "gl_account_id"))
    row = db.session.execute(
        text("SELECT gl_account_id FROM bank_accounts " "WHERE id = :id AND tenant_id = :t"),
        {"id": bank_account_id, "t": tenant_id},
    ).first()
    if row is None:
        raise ReconciliationError("not_found", f"bank_account id={bank_account_id}")
    if row[0] is None:
        raise ReconciliationError(
            "no_bank_gl", f"bank_account id={bank_account_id} has no gl_account_id"
        )
    return row[0]


def _candidates_for_line(
    tenant_id: int,
    gl_account_id: int,
    line: BankStatementLine,
) -> list[tuple[int, date, Decimal]]:
    """Return [(entry_id, posting_date, matched_amount), ...] candidates.

    A candidate is a journal entry that:
    - posts to the bank's GL account,
    - posts on the line's date ± `_DATE_TOLERANCE_DAYS`,
    - matches the line's amount in the correct direction, and
    - is not already matched to another statement line.

    Direction:
        line.credit > 0 → entry's bank-GL DEBIT equals line.credit
        line.debit  > 0 → entry's bank-GL CREDIT equals line.debit

    Confirmed schema: `journal_entries.posting_date` (DATE),
    `journal_lines(entry_id, account_id, debit, credit)`.
    """
    _columns_present("journal_entries", ("id", "tenant_id", "posting_date"))
    _columns_present("journal_lines", ("id", "entry_id", "account_id", "debit", "credit"))

    amount = line.credit if line.credit > 0 else line.debit
    side_col = "jl.debit" if line.credit > 0 else "jl.credit"

    start = line.transaction_date - timedelta(days=_DATE_TOLERANCE_DAYS)
    end = line.transaction_date + timedelta(days=_DATE_TOLERANCE_DAYS)

    sql = text(
        f"""
        SELECT je.id, je.posting_date AS posted_date, {side_col} AS amt
        FROM journal_entries je
        JOIN journal_lines jl ON jl.entry_id = je.id
        WHERE je.tenant_id = :t
          AND jl.account_id = :gl
          AND je.posting_date BETWEEN :start AND :end
          AND {side_col} BETWEEN :amt_low AND :amt_high
          AND NOT EXISTS (
              SELECT 1 FROM bank_statement_lines b
              WHERE b.tenant_id = :t
                AND b.matched_journal_entry_id = je.id
          )
        ORDER BY ABS(je.posting_date - :target_date), je.id
        """
    )
    amt_low = amount - _MATCH_TOLERANCE
    amt_high = amount + _MATCH_TOLERANCE
    try:
        rows = db.session.execute(
            sql,
            {
                "t": tenant_id,
                "gl": gl_account_id,
                "start": start,
                "end": end,
                "amt_low": amt_low,
                "amt_high": amt_high,
                "target_date": line.transaction_date,
            },
        ).all()
    except ProgrammingError as exc:
        # Belt-and-braces on top of `_columns_present`. If the query
        # references a column the check missed (e.g. a type mismatch
        # in `posting_date`), surface the raw error but with the
        # ASSUMPTIONS block as context.
        raise ReconciliationError(
            "schema_mismatch",
            f"candidate query failed: {exc.orig}. See the ASSUMPTIONS "
            f"block at the top of reconciliation_service.py.",
        ) from exc
    return [(int(r[0]), r[1], Decimal(str(r[2]))) for r in rows]


def auto_match(tenant_id: int, import_id: int) -> dict:
    """Auto-match every unmatched line in an import.

    Returns a summary: ``{"matched": int, "unmatched": int}``. Does
    not commit. A line with multiple candidates matches the one with
    the closest date (tie-broken by entry id) — see
    `_candidates_for_line`'s ORDER BY.

    Flushes after each match. The `NOT EXISTS` clause in
    `_candidates_for_line` reads `bank_statement_lines.matched_journal
    _entry_id` from the DB, but the ORM assignment is in memory. The
    test session has `autoflush=False` (so a fixture's in-progress
    rollback isn't short-circuited), so a bare assignment is invisible
    to the next iteration's query — two statement lines with the same
    amount and date would double-match the same journal entry. The
    `test_auto_match_rejects_already_matched_entry` test guards this.
    """
    imp = db.session.get(BankStatementImport, import_id)
    if imp is None or imp.tenant_id != tenant_id:
        raise ReconciliationError("not_found", f"import id={import_id}")
    gl_account_id = _bank_gl_account_id(tenant_id, imp.bank_account_id)

    lines = (
        db.session.query(BankStatementLine)
        .filter_by(tenant_id=tenant_id, import_id=import_id)
        .filter(BankStatementLine.match_status == "unmatched")
        .order_by(BankStatementLine.line_number)
        .all()
    )

    matched = 0
    for line in lines:
        candidates = _candidates_for_line(tenant_id, gl_account_id, line)
        if not candidates:
            continue
        entry_id, _posted_date, _amt = candidates[0]
        line.matched_journal_entry_id = entry_id
        line.match_status = "auto_matched"
        line.matched_at = datetime.now(UTC)
        # See the docstring above — this flush is load-bearing.
        db.session.flush()
        matched += 1

    return {"matched": matched, "unmatched": len(lines) - matched}


def match_manually(
    tenant_id: int,
    line_id: int,
    journal_entry_id: int,
    *,
    actor_id: int | None = None,
) -> None:
    """Bind a statement line to a journal entry, refusing if either side
    is already matched. Does not commit.
    """
    line = db.session.get(BankStatementLine, line_id)
    if line is None or line.tenant_id != tenant_id:
        raise ReconciliationError("not_found", f"line id={line_id}")
    if line.match_status in ("auto_matched", "manual_matched"):
        raise ReconciliationError(
            "already_matched",
            f"line id={line_id} already matched to entry " f"{line.matched_journal_entry_id}",
        )

    existing = (
        db.session.query(BankStatementLine.id)
        .filter_by(
            tenant_id=tenant_id,
            matched_journal_entry_id=journal_entry_id,
        )
        .first()
    )
    if existing is not None:
        raise ReconciliationError(
            "already_matched",
            f"journal entry id={journal_entry_id} is already matched to " f"line id={existing[0]}",
        )

    line.matched_journal_entry_id = journal_entry_id
    line.match_status = "manual_matched"
    line.matched_at = datetime.now(UTC)
    line.matched_by_user_id = actor_id


def unmatch(tenant_id: int, line_id: int) -> None:
    """Clear a match. Does not commit."""
    line = db.session.get(BankStatementLine, line_id)
    if line is None or line.tenant_id != tenant_id:
        raise ReconciliationError("not_found", f"line id={line_id}")
    line.matched_journal_entry_id = None
    line.match_status = "unmatched"
    line.matched_at = None
    line.matched_by_user_id = None


def finalise(
    tenant_id: int,
    import_id: int,
    *,
    actor_id: int | None = None,
) -> BankReconciliation:
    """Snapshot the GL balance for the statement period into a
    `BankReconciliation` row. Does not commit.

    Computes `gl_closing_balance` as the net debit on the bank's GL
    account through `statement_period_end`:

        SUM(jl.debit) - SUM(jl.credit)

    (debit balance — bank is an asset). `difference = statement_closing
    - gl_closing`. Status `completed` when |difference| ≤ 1 cent;
    `in_progress` otherwise, with the residual visible.
    """
    imp = db.session.get(BankStatementImport, import_id)
    if imp is None or imp.tenant_id != tenant_id:
        raise ReconciliationError("not_found", f"import id={import_id}")

    _columns_present("journal_entries", ("id", "tenant_id", "posting_date"))
    _columns_present("journal_lines", ("id", "entry_id", "account_id", "debit", "credit"))
    gl_account_id = _bank_gl_account_id(tenant_id, imp.bank_account_id)

    gl_closing = db.session.execute(
        text(
            """
            SELECT COALESCE(SUM(jl.debit) - SUM(jl.credit), 0)
            FROM journal_entries je
            JOIN journal_lines jl ON jl.entry_id = je.id
            WHERE je.tenant_id = :t
              AND jl.account_id = :gl
              AND je.posting_date <= :end
            """
        ),
        {"t": tenant_id, "gl": gl_account_id, "end": imp.statement_period_end},
    ).scalar()
    gl_closing = Decimal(str(gl_closing or 0))

    statement_closing = imp.closing_balance or Decimal("0")
    difference = statement_closing - gl_closing

    counts = db.session.execute(
        text(
            """
            SELECT
              SUM(CASE WHEN match_status IN ('auto_matched','manual_matched')
                       THEN 1 ELSE 0 END),
              SUM(CASE WHEN match_status = 'unmatched' THEN 1 ELSE 0 END)
            FROM bank_statement_lines
            WHERE tenant_id = :t AND import_id = :i
            """
        ),
        {"t": tenant_id, "i": import_id},
    ).one()
    matched_count = int(counts[0] or 0)
    unmatched_statement_count = int(counts[1] or 0)

    unmatched_gl_count = db.session.execute(
        text(
            """
            SELECT COUNT(*)
            FROM journal_entries je
            JOIN journal_lines jl ON jl.entry_id = je.id
            WHERE je.tenant_id = :t
              AND jl.account_id = :gl
              AND je.posting_date BETWEEN :start AND :end
              AND NOT EXISTS (
                  SELECT 1 FROM bank_statement_lines b
                  WHERE b.tenant_id = :t
                    AND b.matched_journal_entry_id = je.id
              )
            """
        ),
        {
            "t": tenant_id,
            "gl": gl_account_id,
            "start": imp.statement_period_start,
            "end": imp.statement_period_end,
        },
    ).scalar()
    unmatched_gl_count = int(unmatched_gl_count or 0)

    rec = BankReconciliation(
        tenant_id=tenant_id,
        bank_account_id=imp.bank_account_id,
        statement_period_start=imp.statement_period_start,
        statement_period_end=imp.statement_period_end,
        statement_closing_balance=statement_closing,
        gl_closing_balance=gl_closing,
        difference=difference,
        status="completed" if abs(difference) <= _MATCH_TOLERANCE else "in_progress",
        matched_count=matched_count,
        unmatched_statement_count=unmatched_statement_count,
        unmatched_gl_count=unmatched_gl_count,
        reconciled_by_user_id=actor_id,
        reconciled_at=datetime.now(UTC),
    )
    db.session.add(rec)

    # ADR-0045 R1.15 - update the fast-path cache. The GL remains
    # the source of truth; current_balance is a denormalised read for
    # the accounts list. Deferred from Part 2 to Part 5 by
    # docs/30_phase5_plan.md line 228.
    account = db.session.get(BankAccount, imp.bank_account_id)
    if account is not None:
        account.current_balance = gl_closing
        account.current_balance_date = imp.statement_period_end

    imp.status = "reconciled"

    return rec
