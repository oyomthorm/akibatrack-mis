"""Cash flow statement service.

Direct method (ADR-0041 §D5): every journal line on a cash account
represents a cash receipt or payment. Lines are grouped by the
``source_kind`` of their parent entry; each kind is classified into
operating / investing / financing per ``CASH_FLOW_CATEGORY``.

Direction (inflow vs outflow) is derived from the sign of the net
movement (debit - credit) on cash accounts:
  - net > 0: net debit to cash = net inflow
  - net < 0: net credit to cash = net outflow

Reversals (``<kind>.reversal``) inherit their base kind's
classification and are grouped with their base kind's amount. A
deposit followed by a reversal shows as zero net on the same line.

Two guards:
  1. Unclassified source kind -> ReportError("unclassified_source_kind").
     A cash-touching entry with no classification means the constant
     drifted from the services that post. Fail loudly at render time,
     not silently at audit time.
  2. Reconciliation -> ReportError("cash_flow_does_not_reconcile").
     beginning_cash + net_change == ending_cash, where beginning and
     ending are the balance of CASH_ACCOUNTS at the two boundary dates
     and net_change is the sum of per-source-kind movements in the
     period. Fails when the CASH_ACCOUNTS set drifts from what the
     query uses, or when a section subtotal is miscomputed.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.reports.classification import (
    CASH_ACCOUNTS,
    CASH_FLOW_CATEGORY,
    CASH_FLOW_LABELS,
    ReportError,
)

from .period import ReportPeriod, prior_period

SECTION_ORDER = ("operating", "investing", "financing")

SECTION_LABELS = {
    "operating": "OPERATING ACTIVITIES",
    "investing": "INVESTING ACTIVITIES",
    "financing": "FINANCING ACTIVITIES",
}

SECTION_SUBTOTAL_LABELS = {
    "operating": "Net Cash from Operating Activities",
    "investing": "Net Cash from Investing Activities",
    "financing": "Net Cash from Financing Activities",
}


@dataclass(frozen=True)
class CashFlowLine:
    source_kind: str  # base kind (reversals folded into base)
    label: str
    amount: Decimal


@dataclass(frozen=True)
class CashFlowSection:
    key: str  # "operating" | "investing" | "financing"
    label: str
    lines: tuple[CashFlowLine, ...]
    subtotal_label: str
    subtotal: Decimal


@dataclass(frozen=True)
class CashFlowColumn:
    period: ReportPeriod
    sections: tuple[CashFlowSection, ...]
    net_change_in_cash: Decimal
    beginning_cash: Decimal
    ending_cash: Decimal


@dataclass(frozen=True)
class CashFlowStatement:
    current: CashFlowColumn
    prior: CashFlowColumn


def _base_kind(source_kind: str) -> str:
    """Strip the reversal suffix; reversals group with their base kind."""
    if source_kind.endswith(".reversal"):
        return source_kind.removesuffix(".reversal")
    return source_kind


def _resolve_category(source_kind: str) -> str | None:
    """Category for a source_kind; reversals inherit base kind's."""
    if source_kind in CASH_FLOW_CATEGORY:
        return CASH_FLOW_CATEGORY[source_kind]
    if source_kind.endswith(".reversal"):
        base = source_kind.removesuffix(".reversal")
        if base in CASH_FLOW_CATEGORY:
            return CASH_FLOW_CATEGORY[base]
    return None


def _label_for(source_kind: str) -> str:
    """Human label for a base source kind."""
    if source_kind in CASH_FLOW_LABELS:
        return CASH_FLOW_LABELS[source_kind]
    parts = source_kind.replace(".", " ").replace("_", " ").split()
    if not parts:
        return source_kind
    return " ".join([parts[0].capitalize()] + [p.lower() for p in parts[1:]])


class CashFlowService:
    @classmethod
    def compute(
        cls,
        period: ReportPeriod,
        comparative: ReportPeriod | None = None,
    ) -> CashFlowStatement:
        if comparative is None:
            comparative = prior_period(period)

        current = cls._compute_column(period)
        prior = cls._compute_column(comparative)
        return CashFlowStatement(current=current, prior=prior)

    @classmethod
    def _compute_column(cls, period: ReportPeriod) -> CashFlowColumn:
        tenant_id = get_tenant_id()
        cash_codes = tuple(sorted(CASH_ACCOUNTS))

        # 1. Per-source-kind movement on cash accounts in the period.
        movement_rows = db.session.execute(
            text("""
                SELECT je.source_kind AS source_kind,
                       COALESCE(
                           SUM(jl.debit) - SUM(jl.credit), 0
                       ) AS net_movement
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE je.tenant_id = :tenant_id
                  AND je.posting_date BETWEEN :start AND :end
                  AND ga.code = ANY(:cash_codes)
                GROUP BY je.source_kind
            """),
            {
                "tenant_id": tenant_id,
                "start": period.start,
                "end": period.end,
                "cash_codes": list(cash_codes),
            },
        ).fetchall()

        # 2. Group by category, then by base kind (reversals folded in).
        grouped: dict[str, dict[str, Decimal]] = {
            cat: defaultdict(Decimal) for cat in SECTION_ORDER
        }
        for row in movement_rows:
            category = _resolve_category(row.source_kind)
            if category is None:
                raise ReportError(
                    "unclassified_source_kind",
                    f"Cash flow: source_kind {row.source_kind!r} has no "
                    f"classification in CASH_FLOW_CATEGORY. Add it to "
                    f"classification.py before this kind can appear in "
                    f"a statement.",
                )
            base = _base_kind(row.source_kind)
            grouped[category][base] += Decimal(row.net_movement)

        # 3. Assemble sections.
        sections: list[CashFlowSection] = []
        for cat in SECTION_ORDER:
            lines = [
                CashFlowLine(
                    source_kind=base,
                    label=_label_for(base),
                    amount=amount,
                )
                for base, amount in sorted(
                    grouped[cat].items(),
                    key=lambda item: _label_for(item[0]),
                )
            ]
            subtotal = sum((ln.amount for ln in lines), start=Decimal("0"))
            sections.append(
                CashFlowSection(
                    key=cat,
                    label=SECTION_LABELS[cat],
                    lines=tuple(lines),
                    subtotal_label=SECTION_SUBTOTAL_LABELS[cat],
                    subtotal=subtotal,
                )
            )

        # 4. Aggregate totals.
        net_change = sum((s.subtotal for s in sections), start=Decimal("0"))
        beginning = cls._cash_balance(tenant_id, cash_codes, period.start - timedelta(days=1))
        ending = cls._cash_balance(tenant_id, cash_codes, period.end)

        # 5. Reconciliation assertion (ADR-0041 §D5).
        if beginning + net_change != ending:
            raise ReportError(
                "cash_flow_does_not_reconcile",
                f"Period {period.start} .. {period.end}: "
                f"beginning={beginning} + net_change={net_change} "
                f"= {beginning + net_change} != ending={ending}. "
                f"Either CASH_ACCOUNTS has drifted from the query, or "
                f"a section subtotal is miscomputed.",
            )

        return CashFlowColumn(
            period=period,
            sections=tuple(sections),
            net_change_in_cash=net_change,
            beginning_cash=beginning,
            ending_cash=ending,
        )

    @classmethod
    def _cash_balance(
        cls,
        tenant_id: int,
        cash_codes: tuple[str, ...],
        as_of: "date",  # - imported for annotation only
    ) -> Decimal:
        """Sum debit - credit on cash accounts through ``as_of``."""
        row = db.session.execute(
            text("""
                SELECT COALESCE(SUM(jl.debit) - SUM(jl.credit), 0) AS bal
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE je.tenant_id = :tenant_id
                  AND je.posting_date <= :as_of
                  AND ga.code = ANY(:cash_codes)
            """),
            {
                "tenant_id": tenant_id,
                "as_of": as_of,
                "cash_codes": list(cash_codes),
            },
        ).scalar()
        return Decimal(row or 0)
