"""Trial balance (ADR-0028).

The trial balance is a snapshot of every GL account's net position
as of a given date. It sums `journal_lines` grouped by account,
filtered to entries whose `posting_date` is on or before the
snapshot date.

The list of debits sums to the list of credits — always. That is the
invariant the Phase 3 exit criterion names:

    Trial balance balances after every test.

The service computes the balance; it does not write anything. It is
read-only.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import func

from app.extensions import db
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)


class TrialBalanceError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class _AggregateRow(NamedTuple):
    code: str
    name: str
    type: str
    total_debit: Decimal
    total_credit: Decimal


class TrialBalanceService:
    @classmethod
    def compute(
        cls,
        as_of: date | None = None,
        include_zero: bool = False,
    ) -> dict:
        """Return the trial balance as of ``as_of``.

        ``as_of`` defaults to today. The result:

            {
              "as_of": date(...),
              "lines": [
                {"code": "1010", "name": "Cash on Hand",
                 "type": "asset",
                 "debit": Decimal("150000.00"),
                 "credit": Decimal("0.00"),
                 "net": Decimal("150000.00")},
                ...
              ],
              "total_debit": Decimal("150000.00"),
              "total_credit": Decimal("150000.00"),
              "balanced": True,
            }

        ``include_zero`` controls whether accounts with no activity
        on or before ``as_of`` are included. The default (False)
        omits them, matching how a printed trial balance is usually
        presented.

        RLS scopes both queries to the current tenant. The service
        does not add a tenant filter.
        """
        if as_of is None:
            as_of = date.today()

        rows = cls._merge_rows(as_of)

        lines = []
        for row in rows:
            debit = row.total_debit or Decimal("0.00")
            credit = row.total_credit or Decimal("0.00")
            if not include_zero and debit == 0 and credit == 0:
                continue
            lines.append(
                {
                    "code": row.code,
                    "name": row.name,
                    "type": row.type,
                    "debit": debit,
                    "credit": credit,
                    "net": debit - credit,
                }
            )

        total_debit = sum(
            (l["debit"] for l in lines),
            start=Decimal("0.00"),
        )
        total_credit = sum(
            (l["credit"] for l in lines),
            start=Decimal("0.00"),
        )

        return {
            "as_of": as_of,
            "lines": lines,
            "total_debit": total_debit,
            "total_credit": total_credit,
            "balanced": total_debit == total_credit,
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @classmethod
    def _merge_rows(cls, as_of: date) -> list[_AggregateRow]:
        """Return one `_AggregateRow` per GL account.

        Two queries: one for the chart of accounts, one for the
        aggregated balances as of ``as_of``. The two are joined in
        Python.

        Why two queries rather than one LEFT JOIN: a LEFT JOIN from
        `gl_accounts` to `journal_lines` to `journal_entries` with
        the date filter on the outermost table does not behave as
        expected. In a LEFT JOIN, a `WHERE`-clause filter on the
        right side's columns collapses the join to an INNER JOIN;
        a filter in the `ON` clause preserves the outer rows but
        leaves the sum over rows that should have been excluded.
        The Python merge is unambiguous.

        At the expected chart size (20–50 accounts per tenant), the
        overhead of the second query is negligible.
        """
        # Query 1: the chart of accounts, RLS-scoped.
        accounts = (
            db.session.query(
                GLAccount.id,
                GLAccount.code,
                GLAccount.name,
                GLAccount.type,
            )
            .order_by(GLAccount.code.asc())
            .all()
        )

        if not accounts:
            return []

        # Query 2: aggregated lines, only for entries within the
        # window. A single GROUP BY.
        aggregate = {
            row[0]: (
                row[1] or Decimal("0.00"),  # total_debit
                row[2] or Decimal("0.00"),  # total_credit
            )
            for row in (
                db.session.query(
                    JournalLine.account_id,
                    func.sum(JournalLine.debit),
                    func.sum(JournalLine.credit),
                )
                .join(
                    JournalEntry,
                    JournalEntry.id == JournalLine.entry_id,
                )
                .filter(JournalEntry.posting_date <= as_of)
                .group_by(JournalLine.account_id)
                .all()
            )
        }

        zero = Decimal("0.00")
        return [
            _AggregateRow(
                code=a.code,
                name=a.name,
                type=a.type,
                total_debit=aggregate.get(a.id, (zero, zero))[0],
                total_credit=aggregate.get(a.id, (zero, zero))[1],
            )
            for a in accounts
        ]
