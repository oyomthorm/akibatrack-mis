"""Report routes.

Part 1 commit 2 adds /income-statement with HTML and CSV rendering.
The landing page and the other two statements land in commits 3-4.

Permission gating uses the codebase's `has_permission` helper inline,
not a decorator — see phase3_state.md §4.5.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from flask import Response, abort, render_template, request
from flask_login import current_user, login_required

from app.core.security.rbac import has_permission
from app.tenants.reports.forms import ReportAsOfForm, ReportPeriodForm
from app.tenants.reports.services.balance_sheet_service import (
    BalanceSheetService,
)
from app.tenants.reports.services.cash_flow_service import (
    CashFlowService,
)
from app.tenants.reports.services.income_statement_service import (
    IncomeStatementService,
)
from app.tenants.reports.services.period import ReportPeriod

from .blueprint import bp

# ---------------------------------------------------------------------------
# Landing page
# ---------------------------------------------------------------------------


@bp.route("/")
@login_required
def index():
    if not has_permission(current_user, "report.view"):
        abort(403)
    return render_template("reports/index.html")


# ---------------------------------------------------------------------------
# Income statement
# ---------------------------------------------------------------------------


@bp.route("/income-statement")
@login_required
def income_statement():
    if not has_permission(current_user, "report.view"):
        abort(403)

    form = ReportPeriodForm(formdata=request.args)
    period = _resolve_period(form)

    statement = IncomeStatementService.compute(period)

    if request.args.get("format") == "csv":
        if not has_permission(current_user, "report.export"):
            abort(403)
        return _csv_response(
            _income_statement_csv(statement),
            filename="income-statement",
        )

    return render_template(
        "reports/income_statement.html",
        statement=statement,
        form=form,
    )


# ---------------------------------------------------------------------------
# Balance sheet
# ---------------------------------------------------------------------------


@bp.route("/balance-sheet")
@login_required
def balance_sheet():
    if not has_permission(current_user, "report.view"):
        abort(403)

    form = ReportAsOfForm(formdata=request.args)
    as_of = _resolve_as_of(form)

    statement = BalanceSheetService.compute(as_of=as_of)

    if request.args.get("format") == "csv":
        if not has_permission(current_user, "report.export"):
            abort(403)
        return _csv_response(
            _balance_sheet_csv(statement),
            filename="balance-sheet",
        )

    return render_template(
        "reports/balance_sheet.html",
        statement=statement,
        form=form,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_period(form: ReportPeriodForm) -> ReportPeriod:
    """Return the period the user picked, or a sensible default.

    FlaskForm binds formdata from ``request.form`` on POST and from
    ``request.args`` on GET. ``form.is_submitted()`` is False on GET,
    so query args must be checked explicitly — otherwise a URL like
    ``?start=2025-01-01&end=2025-03-31`` is silently ignored.

    If validation fails (e.g. end before start), the caller falls back
    to the default period; form errors stay populated on ``form`` so
    the template renders them.
    """
    today = date.today()
    default_start = today.replace(day=1)
    default_end = today

    has_query_params = bool(request.args.get("start") or request.args.get("end"))

    if has_query_params or form.is_submitted():
        if form.validate():
            return form.to_period()
        # Validation failed. Fall through to default period; leave
        # form.start.data / form.end.data as the user submitted them so
        # the template shows what they typed alongside the error.
        return ReportPeriod(start=default_start, end=default_end)

    form.start.data = default_start
    form.end.data = default_end
    return ReportPeriod(start=default_start, end=default_end)


def _csv_response(content: str, *, filename: str) -> Response:
    return Response(
        content,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={filename}.csv",
        },
    )


def _income_statement_csv(statement) -> str:
    """Render the income statement as CSV per ADR-0041 §D11.

    Columns: Section, Line, Code, Current, Comparative.
    Subtotals appear with an empty Code column. NET INCOME appears in
    the Section column for prominence.
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Section", "Line", "Code", "Current", "Comparative"])

    for idx, section_current in enumerate(statement.current.sections):
        section_prior = statement.prior.sections[idx]

        for line_idx, line_current in enumerate(section_current.lines):
            line_prior = section_prior.lines[line_idx]
            writer.writerow(
                [
                    section_current.label,
                    line_current.label,
                    line_current.code,
                    f"{line_current.amount:.2f}",
                    f"{line_prior.amount:.2f}",
                ]
            )

        writer.writerow(
            [
                section_current.label,
                section_current.subtotal_label,
                "",
                f"{section_current.subtotal:.2f}",
                f"{section_prior.subtotal:.2f}",
            ]
        )

    writer.writerow(
        [
            "NET INCOME",
            "",
            "",
            f"{statement.current.net_income:.2f}",
            f"{statement.prior.net_income:.2f}",
        ]
    )

    return output.getvalue()


def _resolve_as_of(form: ReportAsOfForm) -> date:
    """Return the user's as-of date, or today's date."""
    if request.args.get("as_of") or form.is_submitted():
        if form.validate():
            return form.as_of.data
    form.as_of.data = date.today()
    return date.today()


def _balance_sheet_csv(statement) -> str:
    """Render the balance sheet as CSV per ADR-0041 §D11.

    Columns: Section, Line, Code, Current, Comparative.
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Section", "Line", "Code", "Current", "Comparative"])

    # Asset sections (arbitrary number, iterated by index so current
    # and comparative stay aligned).
    for idx, cur in enumerate(statement.current.asset_sections):
        pri = statement.prior.asset_sections[idx]
        for line_idx, line_cur in enumerate(cur.lines):
            line_pri = pri.lines[line_idx]
            writer.writerow(
                [
                    f"ASSETS / {cur.label}",
                    line_cur.label,
                    line_cur.code,
                    f"{line_cur.amount:.2f}",
                    f"{line_pri.amount:.2f}",
                ]
            )
        writer.writerow(
            [
                f"ASSETS / {cur.label}",
                cur.subtotal_label,
                "",
                f"{cur.subtotal:.2f}",
                f"{pri.subtotal:.2f}",
            ]
        )
    writer.writerow(
        [
            "ASSETS",
            "TOTAL ASSETS",
            "",
            f"{statement.current.total_assets:.2f}",
            f"{statement.prior.total_assets:.2f}",
        ]
    )

    # Liabilities and equity sections
    for section_label, cur, pri in [
        ("LIABILITIES & EQUITY", statement.current.liabilities, statement.prior.liabilities),
        ("LIABILITIES & EQUITY", statement.current.equity, statement.prior.equity),
    ]:
        for line_idx, line_cur in enumerate(cur.lines):
            line_pri = pri.lines[line_idx]
            writer.writerow(
                [
                    f"{section_label} / {cur.label}",
                    line_cur.label,
                    line_cur.code,
                    f"{line_cur.amount:.2f}",
                    f"{line_pri.amount:.2f}",
                ]
            )
        writer.writerow(
            [
                f"{section_label} / {cur.label}",
                cur.subtotal_label,
                "",
                f"{cur.subtotal:.2f}",
                f"{pri.subtotal:.2f}",
            ]
        )

    writer.writerow(
        [
            "LIABILITIES & EQUITY",
            "TOTAL LIABILITIES AND EQUITY",
            "",
            f"{statement.current.total_liabilities_and_equity:.2f}",
            f"{statement.prior.total_liabilities_and_equity:.2f}",
        ]
    )

    return output.getvalue()


# ---------------------------------------------------------------------------
# Cash flow statement
# ---------------------------------------------------------------------------


@bp.route("/cash-flow")
@login_required
def cash_flow():
    if not has_permission(current_user, "report.view"):
        abort(403)

    form = ReportPeriodForm(formdata=request.args)
    period = _resolve_period(form)

    statement = CashFlowService.compute(period)

    if request.args.get("format") == "csv":
        if not has_permission(current_user, "report.export"):
            abort(403)
        return _csv_response(
            _cash_flow_csv(statement),
            filename="cash-flow",
        )

    return render_template(
        "reports/cash_flow.html",
        statement=statement,
        form=form,
    )


def _cash_flow_csv(statement) -> str:
    """Render the cash flow statement as CSV per ADR-0041 §D11.

    Columns: Section, Line, Code, Current, Comparative.
    Code is the source_kind (cash flow has no chart account per line —
    classification is by source_kind, not account). The reconciliation
    rows appear under a RECONCILIATION section for prominence.
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Section", "Line", "Code", "Current", "Comparative"])

    for idx, cur in enumerate(statement.current.sections):
        pri = statement.prior.sections[idx]

        for line_idx, line_cur in enumerate(cur.lines):
            line_pri = pri.lines[line_idx]
            writer.writerow(
                [
                    cur.label,
                    line_cur.label,
                    line_cur.source_kind,
                    f"{line_cur.amount:.2f}",
                    f"{line_pri.amount:.2f}",
                ]
            )
        writer.writerow(
            [
                cur.label,
                cur.subtotal_label,
                "",
                f"{cur.subtotal:.2f}",
                f"{pri.subtotal:.2f}",
            ]
        )

    cur = statement.current
    pri = statement.prior
    writer.writerow(
        [
            "RECONCILIATION",
            "NET CHANGE IN CASH",
            "",
            f"{cur.net_change_in_cash:.2f}",
            f"{pri.net_change_in_cash:.2f}",
        ]
    )
    writer.writerow(
        [
            "RECONCILIATION",
            "CASH AT BEGINNING OF PERIOD",
            "",
            f"{cur.beginning_cash:.2f}",
            f"{pri.beginning_cash:.2f}",
        ]
    )
    writer.writerow(
        [
            "RECONCILIATION",
            "CASH AT END OF PERIOD",
            "",
            f"{cur.ending_cash:.2f}",
            f"{pri.ending_cash:.2f}",
        ]
    )

    return output.getvalue()
