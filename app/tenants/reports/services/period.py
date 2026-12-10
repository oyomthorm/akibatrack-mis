"""Period arithmetic for report comparatives.

Per ADR-0041 §D7:
  - Income Statement and Cash Flow compare against the prior period.
  - Balance Sheet compares against prior fiscal year-end.

The fiscal year is the calendar year in Phase 5. ``prior_fiscal_year_end``
already reads ``fiscal_year_start_month`` as a parameter (defaulting to 1
at the call site in Phase 5, sourced from the tenant in Phase 6 when
ADR-0044's config UI lands).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class ReportPeriod:
    """Inclusive date range for a report.

    ``start`` and ``end`` are both inclusive. A one-day period has
    ``start == end``.
    """

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError(f"ReportPeriod start ({self.start}) is after " f"end ({self.end})")

    @property
    def length_days(self) -> int:
        return (self.end - self.start).days + 1


def _is_last_day_of_month(d: date) -> bool:
    """True if ``d`` is the last day of its calendar month."""
    return (d + timedelta(days=1)).month != d.month


def _is_full_calendar_month(period: ReportPeriod) -> bool:
    """True if ``period`` covers exactly one calendar month.

    Requires all three: starts on the 1st, ends on the last day of the
    same month, and both dates in the same calendar month. The third
    condition is the one the previous version was missing; without it,
    any range whose end happens to be a month-end (Q3, full year,
    half-year) incorrectly matched.
    """
    return (
        period.start.day == 1
        and _is_last_day_of_month(period.end)
        and period.start.year == period.end.year
        and period.start.month == period.end.month
    )


def prior_period(period: ReportPeriod) -> ReportPeriod:
    """Comparative period for ``period``.

    When ``period`` covers exactly one calendar month, returns the prior
    calendar month. This is what an accountant expects for a monthly
    income statement or cash flow statement.

    Otherwise (quarters, half-years, full years, partial months, custom
    ranges), returns a same-length period immediately preceding the
    current one.

    Note that "same-length" is not the same as "prior period of the
    same calendar alignment" for quarters and years, because those
    contain months of varying lengths. For a quarterly or annual report,
    the accountant should use a dedicated prior-quarter or prior-year
    function rather than relying on this one. Those functions are out
    of scope for Part 1 (monthly reports are the common case); a future
    ADR introduces them when a real tenant requires quarterly or
    annual comparatives.

    ADR-0041 §D7 describes the comparative as "same-length period
    immediately preceding". This function refines that: prior calendar
    month when the input is exactly one calendar month, same-length
    otherwise.
    """
    if _is_full_calendar_month(period):
        prior_end = period.start - timedelta(days=1)
        prior_start = prior_end.replace(day=1)
        return ReportPeriod(start=prior_start, end=prior_end)

    length = period.length_days
    end = period.start - timedelta(days=1)
    start = end - timedelta(days=length - 1)
    return ReportPeriod(start=start, end=end)


def prior_fiscal_year_end(as_of: date, fiscal_year_start_month: int = 1) -> date:
    """Return the last day of the fiscal year preceding as_of's fiscal year.

    For fiscal_year_start_month=1 (calendar year, the Phase 5 default),
    returns December 31 of the year preceding as_of's year.

    Per ADR-0044 §D3. In Phase 5 the caller passes 1 (all tenants are
    calendar-year). Phase 6 passes tenant.fiscal_year_start_month when
    the config UI lands.
    """
    if not (1 <= fiscal_year_start_month <= 12):
        raise ValueError(f"fiscal_year_start_month must be 1..12, got {fiscal_year_start_month}")
    if as_of.month >= fiscal_year_start_month:
        this_fy_start = as_of.replace(month=fiscal_year_start_month, day=1)
    else:
        this_fy_start = as_of.replace(
            year=as_of.year - 1,
            month=fiscal_year_start_month,
            day=1,
        )
    return this_fy_start - timedelta(days=1)
