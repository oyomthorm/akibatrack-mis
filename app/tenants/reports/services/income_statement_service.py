"""Income statement service.

Reads journal_lines aggregated by account, groups by section per
ADR-0041 §D3, computes subtotals, computes net income. Renders both
the current period and a comparative period.

Sign convention (ADR-0041 §D3):
  - Income accounts: shown positive when they have a credit balance.
    Raw balance is (debit - credit), which is negative for normal
    income activity; display = -raw.
  - Expense accounts: shown positive when they have a debit balance.
    Raw balance is (debit - credit), which is positive for normal
    expense activity; display = raw.

The section subtotal and net income formulas are documented inline in
``_compute_column``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select, text

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import GLAccount
from app.tenants.reports.classification import (
    INCOME_STATEMENT_SECTIONS,
    ReportError,
)

from .period import ReportPeriod, prior_period


@dataclass(frozen=True)
class IncomeStatementLine:
    code: str
    label: str
    amount: Decimal
    contra: bool


@dataclass(frozen=True)
class IncomeStatementSection:
    key: str
    label: str
    lines: tuple[IncomeStatementLine, ...]
    subtotal_label: str
    subtotal: Decimal


@dataclass(frozen=True)
class IncomeStatementColumn:
    period: ReportPeriod
    sections: tuple[IncomeStatementSection, ...]
    net_income: Decimal


@dataclass(frozen=True)
class IncomeStatement:
    current: IncomeStatementColumn
    prior: IncomeStatementColumn


class IncomeStatementService:
    @classmethod
    def compute(
        cls,
        period: ReportPeriod,
        comparative: ReportPeriod | None = None,
    ) -> IncomeStatement:
        """Compute the income statement for ``period``.

        If ``comparative`` is None, it is derived as the prior period
        per ``prior_period()`` (calendar month when the input is one,
        same-length otherwise).
        """
        if comparative is None:
            comparative = prior_period(period)

        current = cls._compute_column(period)
        prior = cls._compute_column(comparative)
        return IncomeStatement(current=current, prior=prior)

    @classmethod
    def _compute_column(cls, period: ReportPeriod) -> IncomeStatementColumn:
        tenant_id = get_tenant_id()

        # 1. Read the tenant's income and expense accounts and their
        # types. Types are needed to compute the display sign for each
        # account, and they must be known even for accounts with no
        # activity in the period (so zero-balance lines render at 0.00
        # per ADR-0041 §D2).
        chart_rows = db.session.execute(
            select(GLAccount.code, GLAccount.type).where(
                GLAccount.tenant_id == tenant_id,
                GLAccount.type.in_(("income", "expense")),
            )
        ).fetchall()
        chart_types = {row.code: row.type for row in chart_rows}

        # 2. Aggregate (debit - credit) per account for the period.
        # ``raw_balance`` is the ledger balance before applying the
        # display-sign convention.
        aggregate_rows = db.session.execute(
            text("""
                SELECT ga.code AS code,
                       COALESCE(SUM(jl.debit) - SUM(jl.credit), 0) AS raw_balance
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE je.tenant_id = :tenant_id
                  AND je.posting_date BETWEEN :start AND :end
                  AND ga.type IN ('income', 'expense')
                GROUP BY ga.code
            """),
            {
                "tenant_id": tenant_id,
                "start": period.start,
                "end": period.end,
            },
        ).fetchall()
        raw_by_code = {row.code: Decimal(row.raw_balance or 0) for row in aggregate_rows}

        # 3. Guard: any income/expense account with non-zero activity in
        # the period must be in a defined section. If not, the section
        # structure is incomplete — raise so the developer adds the
        # section definition before the account can carry real balances.
        defined_codes = {
            line_def["code"]
            for section_def in INCOME_STATEMENT_SECTIONS
            for line_def in section_def["lines"]
        }
        activity_codes = {code for code, raw in raw_by_code.items() if raw != 0}
        unclassified = activity_codes - defined_codes
        if unclassified:
            raise ReportError(
                "unclassified_account",
                "Income/expense accounts with activity but no income "
                f"statement section: {sorted(unclassified)}. Add them "
                f"to INCOME_STATEMENT_SECTIONS in classification.py.",
            )

        # 4. Assemble sections.
        sections: list[IncomeStatementSection] = []
        net_income = Decimal("0")

        for section_def in INCOME_STATEMENT_SECTIONS:
            line_results: list[IncomeStatementLine] = []

            for line_def in section_def["lines"]:
                code = line_def["code"]
                raw = raw_by_code.get(code, Decimal("0"))
                acct_type = chart_types.get(code)

                # Display sign per ADR-0041 §D3.
                if acct_type == "income":
                    display = -raw
                elif acct_type == "expense":
                    display = raw
                else:
                    # Account not in the tenant's chart. ADR-0041 §D2
                    # requires the line to render at 0.00. Any activity
                    # would have been caught by the guard above (an
                    # account with activity but not in chart is
                    # impossible — the aggregate query joins gl_accounts).
                    display = Decimal("0")

                line_results.append(
                    IncomeStatementLine(
                        code=code,
                        label=line_def["label"],
                        amount=display,
                        contra=line_def["contra"],
                    )
                )

            # Section subtotal.
            if section_def["subtotal_kind"] == "difference":
                # MEMBER FINANCE INCOME: non-contra lines add, contra
                # lines subtract. For 4000 (income, non-contra) and
                # 5000 (expense, contra), the result is
                # display_4000 - display_5000, which is what the ADR
                # says NET MEMBER FINANCE INCOME should be.
                subtotal = sum((ln.amount if not ln.contra else -ln.amount) for ln in line_results)
            else:  # "sum"
                subtotal = sum(ln.amount for ln in line_results)

            sections.append(
                IncomeStatementSection(
                    key=section_def["key"],
                    label=section_def["label"],
                    lines=tuple(line_results),
                    subtotal_label=section_def["subtotal_label"],
                    subtotal=subtotal,
                )
            )

            # Net income contribution: subtotal * sign.
            net_income += subtotal * section_def["net_income_sign"]

        return IncomeStatementColumn(
            period=period,
            sections=tuple(sections),
            net_income=net_income,
        )
