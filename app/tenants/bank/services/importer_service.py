"""Generic CSV importer for bank statements (Phase 5 Part 2, ADR-0042 §D2).

The importer is bank-agnostic: it detects columns by header aliasing,
parses the standard date/amount formats, and validates balance
continuity. Bank-specific quirks (e.g. Stanbic's "Value Date" vs
"Transaction Date" priority) land as subclasses when a real Ugandan
CSV sample is available — see ADR-0042 §D2 note on importer classes.

Never commits. The caller owns the transaction boundary, same
convention as `MemberService` / `GLService`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.extensions import db
from app.tenants.bank.models import BankStatementImport, BankStatementLine

#: Column aliases, in priority order. First match wins. Lowercased
#: and stripped before comparison — `_normalise_header` does the work.
_DATE_ALIASES = (
    "transaction_date",
    "trans_date",
    "date",
    "value_date",
    "posting_date",
)
_DESCRIPTION_ALIASES = (
    "description",
    "narrative",
    "details",
    "particulars",
    "memo",
    "narration",
)
_REFERENCE_ALIASES = (
    "reference",
    "ref",
    "ref_no",
    "transaction_id",
    "cheque_no",
    "check_no",
    "cheque_number",
    "check_number",
)
_DEBIT_ALIASES = (
    "debit",
    "withdrawal",
    "withdrawals",
    "dr",
    "debit_amount",
    "money_out",
    "paid_out",
)
_CREDIT_ALIASES = (
    "credit",
    "deposit",
    "deposits",
    "cr",
    "credit_amount",
    "money_in",
    "paid_in",
)
_AMOUNT_ALIASES = ("amount", "transaction_amount", "value")
_BALANCE_ALIASES = (
    "balance",
    "running_balance",
    "balance_after",
    "closing_balance",
    "ledger_balance",
)

#: Date formats tried in order. ISO first (most common in exports),
#: then Uganda-common d/m/Y, then m/d/Y as a last resort.
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y")

#: Tolerance for balance continuity — round to 2dp, then compare with
#: one-cent slack for floating-precision noise on banks that print
#: float-formatted values.
_CONTINUITY_TOLERANCE = Decimal("0.01")


# Deferred import: potential circular dependency with classification module
from app.tenants.bank.classification import BankError  # noqa: E402


class BankImportError(BankError):
    """Raised for any import invariant violation.

    Subclass of `BankError` so routes can catch the whole module's
    errors uniformly. `code` is one of: `duplicate_file`, `empty_file`,
    `unknown_columns`, `balance_discontinuity`, `invalid_date`,
    `invalid_amount`, `no_bank_account`.
    """


def _normalise_header(s: str) -> str:
    """Lowercase, strip, collapse whitespace + separators to underscores."""
    return re.sub(r"[\s\-]+", "_", s.strip().lower())


def _find_column(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    """Return the actual header in `headers` matching any alias, or None."""
    by_norm = {_normalise_header(h): h for h in headers if h}
    for alias in aliases:
        if alias in by_norm:
            return by_norm[alias]
    return None


def _parse_date(s: str) -> date:
    s = (s or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise BankImportError("invalid_date", f"could not parse {s!r}")


def _parse_amount(s: str) -> Decimal:
    """Strip currency symbols, thousands separators, and accounting parens.

    Accepts: ``1,234.56``, ``UGX 1,234.56``, ``(500.00)`` (negative),
    ``-500.00``, ``+500.00``, empty string (→ 0).
    """
    if s is None or s == "":
        return Decimal("0")
    s = str(s).strip()
    if s == "" or s == "-":
        return Decimal("0")
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    # Strip any leading currency token / trailing currency token.
    s = re.sub(r"^[A-Za-z$€£]+\s*", "", s)
    s = re.sub(r"\s*[A-Za-z$€£]+$", "", s)
    # Remove thousands separators.
    s = s.replace(",", "").replace("_", "")
    try:
        value = Decimal(s)
    except InvalidOperation as exc:
        raise BankImportError("invalid_amount", f"could not parse {s!r}") from exc
    return -value if negative else value


def _detect_columns(headers: list[str]) -> dict[str, str | None]:
    """Resolve the canonical → actual-header mapping."""
    columns = {
        "date": _find_column(headers, _DATE_ALIASES),
        "description": _find_column(headers, _DESCRIPTION_ALIASES),
        "reference": _find_column(headers, _REFERENCE_ALIASES),
        "debit": _find_column(headers, _DEBIT_ALIASES),
        "credit": _find_column(headers, _CREDIT_ALIASES),
        "amount": _find_column(headers, _AMOUNT_ALIASES),
        "balance_after": _find_column(headers, _BALANCE_ALIASES),
    }
    if columns["date"] is None:
        raise BankImportError(
            "unknown_columns",
            f"no date column among {headers!r}",
        )
    if columns["description"] is None:
        raise BankImportError(
            "unknown_columns",
            f"no description column among {headers!r}",
        )
    has_two_column = columns["debit"] is not None and columns["credit"] is not None
    has_one_column = columns["amount"] is not None
    if not has_two_column and not has_one_column:
        raise BankImportError(
            "unknown_columns",
            f"need debit+credit OR amount; got {headers!r}",
        )
    return columns


def _validate_continuity(
    rows: list[dict],
    opening_balance: Decimal | None,
    closing_balance: Decimal | None,
) -> None:
    """Raise `BankImportError("balance_discontinuity", ...)` on mismatch.

    Two checks, both optional depending on what the CSV carries:

    1. Row-level: if a row has `balance_after`, the previous balance
       + this row's credit - debit must equal it. Requires `opening_
       balance` to seed the first step, or a prior row's `balance_after`.
    2. Statement-level: if both `opening_balance` and `closing_balance`
       are provided, `opening + sum(credit) - sum(debit) == closing`.

    Silent on success — the check is a guard, not a report.
    """
    running = opening_balance
    for i, row in enumerate(rows, start=1):
        credit = row.get("credit", Decimal("0"))
        debit = row.get("debit", Decimal("0"))
        balance_after = row.get("balance_after")
        if running is not None and balance_after is not None:
            expected = running + credit - debit
            if abs(expected - balance_after) > _CONTINUITY_TOLERANCE:
                raise BankImportError(
                    "balance_discontinuity",
                    f"row {i}: previous={running}, credit={credit}, "
                    f"debit={debit} → expected {expected}, "
                    f"got balance_after={balance_after}",
                )
        if balance_after is not None:
            running = balance_after
        elif running is not None:
            running = running + credit - debit

    if opening_balance is not None and closing_balance is not None and rows:
        sum_credit = sum((r.get("credit", Decimal("0")) for r in rows), Decimal("0"))
        sum_debit = sum((r.get("debit", Decimal("0")) for r in rows), Decimal("0"))
        computed_closing = opening_balance + sum_credit - sum_debit
        if abs(computed_closing - closing_balance) > _CONTINUITY_TOLERANCE:
            raise BankImportError(
                "balance_discontinuity",
                f"opening={opening_balance} + credits={sum_credit} "
                f"- debits={sum_debit} = {computed_closing}, "
                f"but closing={closing_balance}",
            )


def _parse_rows(csv_text: str, columns: dict[str, str | None]) -> list[dict]:
    """Parse CSV text into canonical row dicts.

    Each row: {date, description, reference, debit, credit, balance_after}.
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames is None:
        raise BankImportError("empty_file", "no header row")

    # Re-detect against the real header row (the caller may have
    # already detected against the same headers, but re-verifying
    # here keeps the parser self-contained).
    reader.fieldnames = [h or "" for h in reader.fieldnames]
    columns = _detect_columns(reader.fieldnames)

    rows: list[dict] = []
    for line_no, raw in enumerate(reader, start=2):  # header is line 1
        # Skip blank lines — some banks append trailing newlines.
        if not any((v or "").strip() for v in raw.values() if v is not None):
            continue

        transaction_date = _parse_date(raw[columns["date"]] or "")
        description = (raw[columns["description"]] or "").strip()

        reference = None
        if columns["reference"]:
            reference = (raw[columns["reference"]] or "").strip() or None

        if columns["debit"] is not None and columns["credit"] is not None:
            debit = _parse_amount(raw[columns["debit"]] or "")
            credit = _parse_amount(raw[columns["credit"]] or "")
        else:
            # Single-amount column: positive → credit, negative → debit.
            amount = _parse_amount(raw[columns["amount"]] or "")
            if amount >= 0:
                debit, credit = Decimal("0"), amount
            else:
                debit, credit = -amount, Decimal("0")

        if debit < 0 or credit < 0:
            raise BankImportError(
                "invalid_amount",
                f"row {line_no}: debit/credit must be non-negative "
                f"(got debit={debit}, credit={credit})",
            )

        balance_after: Decimal | None = None
        if columns["balance_after"]:
            balance_raw = (raw[columns["balance_after"]] or "").strip()
            if balance_raw:
                balance_after = _parse_amount(balance_raw)

        rows.append(
            {
                "date": transaction_date,
                "description": description,
                "reference": reference,
                "debit": debit,
                "credit": credit,
                "balance_after": balance_after,
            }
        )

    if not rows:
        raise BankImportError("empty_file", "no data rows")

    return rows


def import_csv(
    tenant_id: int,
    bank_account_id: int,
    filename: str,
    content_bytes: bytes,
    *,
    actor_id: int | None = None,
    opening_balance: Decimal | None = None,
    closing_balance: Decimal | None = None,
) -> BankStatementImport:
    """Import a bank statement CSV. Does not commit.

    Raises `BankImportError` for every recoverable failure mode. The
    caller should catch, surface ``exc.code`` to the user, and decide
    whether to abort or prompt for manual correction.

    Sha256 is computed over the exact bytes — re-uploading the same
    file to the same bank account hits the UNIQUE constraint and is
    surfaced as ``BankImportError("duplicate_file")``.
    """
    if not content_bytes:
        raise BankImportError("empty_file", "zero-byte upload")

    file_sha256 = hashlib.sha256(content_bytes).hexdigest()

    existing = (
        db.session.query(BankStatementImport.id)
        .filter_by(
            tenant_id=tenant_id,
            bank_account_id=bank_account_id,
            file_sha256=file_sha256,
        )
        .first()
    )
    if existing is not None:
        raise BankImportError(
            "duplicate_file",
            f"import id={existing[0]} already has this sha256",
        )

    # Decode. UTF-8-sig strips a BOM if present (very common in
    # Windows-exported bank CSVs). Fall back to cp1252 for the
    # older Windows-1252 exports.
    try:
        csv_text = content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            csv_text = content_bytes.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise BankImportError("empty_file", "could not decode as UTF-8 or CP1252") from exc

    # Detect columns against the header row. `_parse_rows` re-detects,
    # but we need the detection here so the caller can persist the
    # mapping even on a mid-parse failure.
    header_reader = csv.reader(io.StringIO(csv_text))
    headers = next(header_reader, None)
    if not headers:
        raise BankImportError("empty_file", "no header row")
    columns = _detect_columns(headers)

    rows = _parse_rows(csv_text, columns)

    # Infer statement period from row dates. The bank's own
    # statement_period_start/end (printed in the PDF header) is not
    # always in the CSV, so we use the transaction dates.
    period_start = min(r["date"] for r in rows)
    period_end = max(r["date"] for r in rows)

    # Infer opening/closing balance from the first/last row if the
    # caller didn't pass them. This mirrors what a human reading the
    # statement would do — the first row's balance_after minus its
    # movement gives the opening.
    if opening_balance is None and rows[0].get("balance_after") is not None:
        opening_balance = rows[0]["balance_after"] - rows[0]["credit"] + rows[0]["debit"]
    if closing_balance is None and rows[-1].get("balance_after") is not None:
        closing_balance = rows[-1]["balance_after"]

    _validate_continuity(rows, opening_balance, closing_balance)

    imp = BankStatementImport(
        tenant_id=tenant_id,
        bank_account_id=bank_account_id,
        filename=filename,
        file_sha256=file_sha256,
        file_size_bytes=len(content_bytes),
        imported_by_user_id=actor_id,
        statement_period_start=period_start,
        statement_period_end=period_end,
        opening_balance=opening_balance,
        closing_balance=closing_balance,
        line_count=len(rows),
        column_mapping={k: v for k, v in columns.items() if v is not None},
        status="imported",
    )
    db.session.add(imp)
    db.session.flush()  # populate imp.id

    for line_no, row in enumerate(rows, start=1):
        db.session.add(
            BankStatementLine(
                tenant_id=tenant_id,
                import_id=imp.id,
                line_number=line_no,
                transaction_date=row["date"],
                value_date=None,
                description=row["description"],
                reference=row["reference"],
                external_id=None,
                debit=row["debit"],
                credit=row["credit"],
                balance_after=row["balance_after"],
                match_status="unmatched",
            )
        )

    return imp
