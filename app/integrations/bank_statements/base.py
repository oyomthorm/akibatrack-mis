"""Bank statement import interface.

Implementations land in Phase 5, one per bank CSV format. The
interface is source-agnostic: a future API-based statement pull
implements the same `parse` method, reading from the API response
instead of a file.

See ADR-0039 D6-D8.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class StatementLine:
    """One row of a bank statement, in the caller's normalised
    shape.

    `debit` is money out of the account; `credit` is money in.
    Either may be zero but not both. `balance_after` is the
    running balance the bank reports for the line, when the format
    provides one.
    """

    statement_date: date
    value_date: date | None
    description: str
    reference: str | None
    debit: Decimal
    credit: Decimal
    balance_after: Decimal | None


class BankStatementImporter(ABC):
    """A parser for a specific bank's statement format.

    One implementation per bank. The interface has two methods:
    `parse` produces normalised lines from a file, and
    `detect_columns` performs the initial mapping that the import
    wizard displays to the user.
    """

    @abstractmethod
    def parse(
        self,
        *,
        file_bytes: bytes,
        filename: str,
    ) -> list[StatementLine]:
        """Parse a statement file into normalised lines.

        Raises `ValueError` when the file cannot be parsed
        (unrecognised format, malformed row, missing header). The
        caller surfaces the message to the user.
        """

    @abstractmethod
    def detect_columns(self, *, header: list[str]) -> dict[str, int]:
        """Return a mapping from canonical field names to column
        indices in `header`.

        Recognised keys:
            statement_date, value_date, description, reference,
            debit, credit, balance_after

        Missing keys are omitted from the returned dict. The
        wizard uses this to pre-fill the mapping form.
        """

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"
