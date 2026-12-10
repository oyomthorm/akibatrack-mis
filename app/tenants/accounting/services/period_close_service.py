"""Period close and fiscal-year locks (Phase 5 Part 4, ADR-0044).

Lifecycle:

    close_month()  -> creates or closes a month period row (lock only)
    close_year()   -> creates or closes a fiscal-year row; posts closing entry
    reopen()       -> reverses closing entry (for years), clears close audit
    is_locked()    -> True if the date falls inside any closed period

Rules enforced here, not in the schema:

  * Month closes never carry a closing entry. The P&L does not roll up
    monthly; only the year close transfers IS balances to retained
    earnings. A month close is purely a date lock.

  * Year closes post a single compound `period.close` journal entry that
    zeroes every income and expense account with a non-zero balance in
    the fiscal year and nets to 3000 (Retained Earnings). If every IS
    account is already zero, no entry is posted and `closing_entry_id`
    stays NULL.

  * Reopen reverses the closing entry (when one exists) via
    `GLService.reverse()` at the original posting date, so the reversal
    appears in the same period and nets the year's P&L to zero.

  * The lock check lives in `is_locked()`, not in `GLService`. Any
    service that posts a journal entry with a user-supplied posting date
    is responsible for calling `is_locked()` first. Phase 5's only
    caller is `AdjustmentService.post()`.

  * `reopen_reason` must be at least 15 characters. Reasons shorter than
    that are "yes" / "oops" - an audit trail with those is worse than
    none.

All methods raise `PeriodError(code)` on failure. None commit - same
convention as every other service in the codebase.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.platform.tenants.models import TenantConfig
from app.tenants.accounting.models import AccountingPeriod, JournalEntry
from app.tenants.accounting.services.gl_service import GLService


class PeriodError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


_MIN_REOPEN_REASON = 15


def _last_day_of_month(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _add_year_minus_day(d: date) -> date:
    """Return the last day of the fiscal year that starts on ``d``.

    Normal case: (d + 1 year) - 1 day. For a fiscal year that starts on
    Feb 29, the year + 1 does not contain a Feb 29, so the fiscal year
    ends on Feb 28 of the target year - the last day of that February.
    """
    try:
        return d.replace(year=d.year + 1) - timedelta(days=1)
    except ValueError:
        # Only fires when d = Feb 29 and d.year + 1 is not a leap year.
        # The fiscal year that starts Feb 29 ends on Feb 28 of the next
        # year (last day of that February), not Feb 27.
        return date(d.year + 1, 2, 28)


def _fiscal_year_start_month(tenant_id: int) -> int:
    cfg = TenantConfig.query.filter_by(tenant_id=tenant_id).first()
    if cfg is None or cfg.fiscal_year_start_month is None:
        return 1
    return int(cfg.fiscal_year_start_month)


def _fiscal_year_bounds(tenant_id: int, as_of: date) -> tuple[date, date]:
    """Return [start, end] of the fiscal year containing as_of."""
    fsm = _fiscal_year_start_month(tenant_id)
    if as_of.month >= fsm:
        start = as_of.replace(month=fsm, day=1)
    else:
        start = as_of.replace(year=as_of.year - 1, month=fsm, day=1)
    end = _add_year_minus_day(start)
    return start, end


def _fiscal_year_label(start: date, end: date) -> str:
    if start.month == 1 and start.day == 1 and end.month == 12:
        return f"FY{start.year}"
    return f"FY{start.year}-{end.year % 100:02d}"


def _build_closing_entry_lines(
    tenant_id: int,
    start: date,
    end: date,
) -> list[dict]:
    """DR/CR lines to zero every IS account with a non-zero balance.

    Sign convention: for each IS account, balance = sum(debit) - sum(credit).
      balance < 0  -> income (normal credit balance); DR the account for -balance
      balance > 0  -> expense (normal debit balance); CR the account for balance
      balance == 0 -> skip
    Then net (total_dr - total_cr) posts to 3000: CR if profit, DR if loss.
    """
    rows = db.session.execute(
        text("""
            SELECT ga.code,
                   SUM(jl.debit) - SUM(jl.credit) AS balance
            FROM journal_lines jl
            JOIN journal_entries je ON je.id = jl.entry_id
            JOIN gl_accounts ga ON ga.id = jl.account_id
            WHERE je.tenant_id = :tid
              AND je.posting_date BETWEEN :start AND :end
              AND ga.type IN ('income', 'expense')
            GROUP BY ga.code
            HAVING SUM(jl.debit) - SUM(jl.credit) <> 0
        """),
        {"tid": tenant_id, "start": start, "end": end},
    ).fetchall()

    lines: list[dict] = []
    total_dr = Decimal("0")
    total_cr = Decimal("0")
    for row in rows:
        balance = Decimal(row.balance)
        if balance < 0:
            amount = -balance
            lines.append({"code": row.code, "debit": amount, "credit": Decimal("0")})
            total_dr += amount
        else:
            lines.append({"code": row.code, "debit": Decimal("0"), "credit": balance})
            total_cr += balance

    net = total_dr - total_cr
    if net > 0:
        lines.append({"code": "3000", "debit": Decimal("0"), "credit": net})
    elif net < 0:
        lines.append({"code": "3000", "debit": -net, "credit": Decimal("0")})

    return lines


class PeriodCloseService:
    @classmethod
    def close_month(
        cls,
        *,
        tenant_id: int,
        year: int,
        month: int,
        user,
        approver_id: int | None = None,
    ) -> AccountingPeriod:
        start = date(year, month, 1)
        end = _last_day_of_month(start)
        period = cls._get_or_create(
            tenant_id,
            "month",
            start,
            end,
            label=start.strftime("%b %Y"),
        )
        if period.status == "closed":
            raise PeriodError("already_closed", f"month {year}-{month:02d} is already closed")
        period.status = "closed"
        period.closed_at = datetime.now(UTC)
        period.closed_by_user_id = getattr(user, "id", None)
        # ADR-0058 D4: distinct second-actor sign-off of critical-path
        # close. Route layer requires a real approver; CLI passes
        # approver_id=None (bulk system path, audit records closed_by
        # plus approved by absent). Self-approval check below is
        # defense-in-depth: matches savings maker-checker precedent.
        if (
            approver_id is not None
            and getattr(user, "id", None) is not None
            and int(approver_id) == int(user.id)
        ):
            raise PeriodError(
                "self_approval_refused",
                "Approver cannot be the person who initiated the close.",
            )
        period.approved_by_user_id = approver_id
        db.session.flush()
        return period

    @classmethod
    def close_year(
        cls,
        *,
        tenant_id: int,
        fiscal_year_start: date,
        user,
        approver_id: int | None = None,
    ) -> AccountingPeriod:
        start = fiscal_year_start
        end = _add_year_minus_day(start)
        period = cls._get_or_create(
            tenant_id,
            "year",
            start,
            end,
            label=_fiscal_year_label(start, end),
        )
        if period.status == "closed":
            raise PeriodError(
                "already_closed",
                f"fiscal year starting {start} is already closed",
            )

        lines = _build_closing_entry_lines(tenant_id, start, end)
        if lines:
            entry = GLService.post(
                source_kind="period.close",
                source_id=period.id,
                posting_date=end,
                lines=lines,
                tenant_id=tenant_id,
                created_by_user_id=getattr(user, "id", None),
            )
            period.closing_entry_id = entry.id
        else:
            period.closing_entry_id = None

        period.status = "closed"
        period.closed_at = datetime.now(UTC)
        period.closed_by_user_id = getattr(user, "id", None)
        # ADR-0058 D4: distinct second-actor sign-off of critical-path
        # close. Route layer requires a real approver; CLI passes
        # approver_id=None (bulk system path, audit records closed_by
        # plus approved by absent). Self-approval check below is
        # defense-in-depth: matches savings maker-checker precedent.
        if (
            approver_id is not None
            and getattr(user, "id", None) is not None
            and int(approver_id) == int(user.id)
        ):
            raise PeriodError(
                "self_approval_refused",
                "Approver cannot be the person who initiated the close.",
            )
        period.approved_by_user_id = approver_id
        db.session.flush()
        return period

    @classmethod
    def reopen(cls, *, period: AccountingPeriod, user, reason: str) -> None:
        if period.status == "open":
            raise PeriodError("not_closed", "period is already open")
        if not reason or len(reason.strip()) < _MIN_REOPEN_REASON:
            raise PeriodError(
                "reason_too_short",
                f"reopen reason must be at least {_MIN_REOPEN_REASON} characters",
            )

        if period.period_type == "year" and period.closing_entry_id is not None:
            entry = db.session.get(JournalEntry, period.closing_entry_id)
            if entry is not None and entry.reversed_by_entry_id is not None:
                raise PeriodError(
                    "already_reversed",
                    f"closing entry #{entry.id} is already reversed",
                )
            GLService.reverse(
                entry=entry,
                posting_date=entry.posting_date,
                reason=f"Period reopen: {reason.strip()}",
                actor_id=getattr(user, "id", None),
            )

        period.closing_entry_id = None
        period.closed_at = None
        period.closed_by_user_id = None
        period.status = "open"
        period.reopened_at = datetime.now(UTC)
        period.reopened_by_user_id = getattr(user, "id", None)
        period.reopen_reason = reason.strip()
        db.session.flush()

        # A3 / docs/31_phase9_plan.md: reopening a closed period invalidates
        # dependent regulatory returns. mark_stale only touches rows whose
        # period_close_id already points at this period - returns never
        # linked to it are unaffected. Lazy import avoids an
        # accounting -> regulatory module-level dependency.
        from app.tenants.regulatory.service import ReturnService as _ReturnService

        _ReturnService.mark_stale(period.id)

    @classmethod
    def is_locked(cls, tenant_id: int, posting_date: date) -> bool:
        for period_type in ("month", "year"):
            row = AccountingPeriod.query.filter(
                AccountingPeriod.tenant_id == tenant_id,
                AccountingPeriod.period_type == period_type,
                AccountingPeriod.status == "closed",
                AccountingPeriod.start_date <= posting_date,
                AccountingPeriod.end_date >= posting_date,
            ).first()
            if row is not None:
                return True
        return False

    @classmethod
    def _get_or_create(
        cls,
        tenant_id: int,
        period_type: str,
        start: date,
        end: date,
        *,
        label: str,
    ) -> AccountingPeriod:
        period = AccountingPeriod.query.filter_by(
            tenant_id=tenant_id,
            period_type=period_type,
            start_date=start,
        ).first()
        if period is None:
            period = AccountingPeriod(
                tenant_id=tenant_id,
                period_type=period_type,
                start_date=start,
                end_date=end,
                label=label,
                status="open",
            )
            db.session.add(period)
            db.session.flush()
        return period
