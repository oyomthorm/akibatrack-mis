"""Balance sheet service.

Reads journal_lines aggregated by account (all-time through as_of),
groups by section per ADR-0041 §D4, computes subtotals, computes total
assets / liabilities / equity, and asserts the accounting equation.

Sign convention (ADR-0041 §D4):
  - Asset and contra-asset: display = raw (debit - credit). Normal
    asset balances are positive; the contra-asset allowance displays
    negative because its normal balance is a credit.
  - Liability and equity: display = -raw. Normal credit balances become
    positive.
  - Income and expense: not shown in sections. Their cumulative sum is
    added as the computed "Current Period Net Income" line in equity.

About the "Current Period Net Income" line. ADR-0041 §D4 describes it
as fiscal-year-to-date. The Phase 5 reality is that no tenant has any
period-close history yet (period close ships in Part 4), so the IS
accounts hold all-time activity. Computing fiscal-year-to-date would
fail to balance for any tenant with prior-year activity. Computing
all-time-to-as-of balances in every state:
  - Unclosed tenant: Retained Earnings (0) + all-time IS = true equity.
  - Closed tenant: closing entries zeroed prior years, so all-time IS
    equals current-FY IS, and Retained Earnings absorbed closed years.
    Total equity is identical either way.

"Current period" therefore means "since the last period close" — which
is all-time for an unclosed tenant. The label stays per the ADR; a
future ADR amendment (likely in Part 4) may rename it to "Unclosed Net
Income" for clarity.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select, text

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import GLAccount
from app.tenants.reports.classification import (
    BALANCE_SHEET_SECTIONS,
    ReportError,
)

from .period import prior_fiscal_year_end


@dataclass(frozen=True)
class BalanceSheetLine:
    code: str  # empty for computed lines
    label: str
    amount: Decimal
    contra: bool


@dataclass(frozen=True)
class BalanceSheetSection:
    key: str
    label: str
    lines: tuple[BalanceSheetLine, ...]
    subtotal_label: str
    subtotal: Decimal


@dataclass(frozen=True)
class BalanceSheetColumn:
    as_of: date
    asset_sections: tuple[BalanceSheetSection, ...]
    total_assets: Decimal
    liabilities: BalanceSheetSection
    total_liabilities: Decimal
    equity: BalanceSheetSection
    total_equity: Decimal
    total_liabilities_and_equity: Decimal


@dataclass(frozen=True)
class BalanceSheet:
    current: BalanceSheetColumn
    prior: BalanceSheetColumn


class BalanceSheetService:
    @classmethod
    def compute(
        cls,
        as_of: date,
        comparative_as_of: date | None = None,
        fiscal_year_start_month: int = 1,
    ) -> BalanceSheet:
        """Compute the balance sheet as of ``as_of``.

        The comparative column defaults to the prior fiscal year end,
        per ADR-0041 §D7. ``fiscal_year_start_month`` defaults to 1
        (calendar year) — Phase 5's only configuration. Phase 6 passes
        tenant.fiscal_year_start_month.
        """
        if comparative_as_of is None:
            comparative_as_of = prior_fiscal_year_end(
                as_of,
                fiscal_year_start_month,
            )

        current = cls._compute_column(as_of)
        prior = cls._compute_column(comparative_as_of)
        return BalanceSheet(current=current, prior=prior)

    @classmethod
    def _compute_column(cls, as_of: date) -> BalanceSheetColumn:
        tenant_id = get_tenant_id()

        # 1. Chart: code -> type. Every asset/liability/equity account
        # must be in exactly one section; the guard below enforces it.
        chart_rows = db.session.execute(
            select(GLAccount.code, GLAccount.type).where(
                GLAccount.tenant_id == tenant_id,
            )
        ).fetchall()
        chart_types = {row.code: row.type for row in chart_rows}

        # 2. Raw balances (debit - credit) from all-time through as_of.
        aggregate_rows = db.session.execute(
            text("""
                SELECT ga.code AS code,
                       COALESCE(
                           SUM(jl.debit) - SUM(jl.credit), 0
                       ) AS raw_balance
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE je.tenant_id = :tenant_id
                  AND je.posting_date <= :as_of
                GROUP BY ga.code
            """),
            {"tenant_id": tenant_id, "as_of": as_of},
        ).fetchall()
        raw_by_code = {row.code: Decimal(row.raw_balance or 0) for row in aggregate_rows}

        # 3. Guard: every non-IS chart account must be in a section.
        section_codes = {
            line_def["code"]
            for section_def in BALANCE_SHEET_SECTIONS
            for line_def in section_def["lines"]
        }
        unclassified = [
            code
            for code, type_ in chart_types.items()
            if type_ not in ("income", "expense") and code not in section_codes
        ]
        if unclassified:
            raise ReportError(
                "unclassified_account",
                "Balance sheet accounts in chart with no section: "
                f"{sorted(unclassified)}. Add them to "
                f"BALANCE_SHEET_SECTIONS in classification.py.",
            )

        # 4. Assemble sections. Iterate BALANCE_SHEET_SECTIONS in order;
        # each section knows whether it contributes to assets or to
        # liabilities+equity via its 'side' key.
        sections: dict[str, BalanceSheetSection] = {}
        for section_def in BALANCE_SHEET_SECTIONS:
            lines: list[BalanceSheetLine] = []
            for line_def in section_def["lines"]:
                code = line_def["code"]
                raw = raw_by_code.get(code, Decimal("0"))
                display = cls._display_amount(code, raw, chart_types)
                lines.append(
                    BalanceSheetLine(
                        code=code,
                        label=line_def["label"],
                        amount=display,
                        contra=line_def.get("contra", False),
                    )
                )
            subtotal = sum(ln.amount for ln in lines)
            sections[section_def["key"]] = BalanceSheetSection(
                key=section_def["key"],
                label=section_def["label"],
                lines=tuple(lines),
                subtotal_label=section_def["subtotal_label"],
                subtotal=subtotal,
            )

        # 5. Compute "Current Period Net Income" (all-time IS through as_of;
        # see module docstring for why all-time, not fiscal-year-to-date).
        unclosed = cls._compute_unclosed_net_income(raw_by_code, chart_types)

        # 6. Inject the computed line into the equity section.
        equity = sections["equity"]
        equity_with_computed = BalanceSheetSection(
            key=equity.key,
            label=equity.label,
            lines=(
                *equity.lines,
                BalanceSheetLine(
                    code="", label="Current Period Net Income", amount=unclosed, contra=False
                ),
            ),
            subtotal_label=equity.subtotal_label,
            subtotal=equity.subtotal + unclosed,
        )
        sections["equity"] = equity_with_computed

        # 7. Totals: iterate all asset-side sections; sum liabilities and
        # equity separately; compare.
        asset_sections = tuple(
            sections[s["key"]] for s in BALANCE_SHEET_SECTIONS if s["side"] == "assets"
        )
        total_assets = sum(s.subtotal for s in asset_sections)
        liabilities = sections["liabilities"]
        equity = sections["equity"]
        total_liabilities = liabilities.subtotal
        total_equity = equity.subtotal
        total_liabilities_and_equity = total_liabilities + total_equity

        if total_assets != total_liabilities_and_equity:
            raise ReportError(
                "balance_sheet_does_not_balance",
                f"As of {as_of}: Total Assets={total_assets} != "
                f"Total Liabilities + Total Equity="
                f"{total_liabilities_and_equity} "
                f"(Liabilities={total_liabilities}, "
                f"Equity={total_equity}).",
            )

        return BalanceSheetColumn(
            as_of=as_of,
            asset_sections=asset_sections,
            total_assets=total_assets,
            liabilities=liabilities,
            total_liabilities=total_liabilities,
            equity=equity,
            total_equity=total_equity,
            total_liabilities_and_equity=total_liabilities_and_equity,
        )

    @classmethod
    def _display_amount(cls, code, raw, chart_types):
        type_ = chart_types.get(code)
        if type_ is None:
            return Decimal("0")
        type_lower = type_.lower()
        if "asset" in type_lower:
            return raw
        if type_lower in ("liability", "equity", "income"):
            return -raw
        if type_lower == "expense":
            return raw
        raise ReportError(
            "unknown_account_type",
            f"Account {code} has type {type_!r}; expected one of "
            f"asset / asset_contra / liability / equity / income / expense.",
        )

    @classmethod
    def _compute_unclosed_net_income(cls, raw_by_code, chart_types):
        total = Decimal("0")
        for code, type_ in chart_types.items():
            if type_.lower() not in ("income", "expense"):
                continue
            total += -raw_by_code.get(code, Decimal("0"))
        return total
