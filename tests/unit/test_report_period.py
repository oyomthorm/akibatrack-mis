"""ReportPeriod arithmetic and prior-period / prior-fiscal-year resolution.

Per ADR-0041 §D7 and ADR-0044 §D3.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.tenants.reports.services.period import (
    ReportPeriod,
    prior_fiscal_year_end,
    prior_period,
)

# ---- ReportPeriod basics --------------------------------------------------


def test_report_period_rejects_reversed_range():
    with pytest.raises(ValueError):
        ReportPeriod(start=date(2025, 9, 30), end=date(2025, 9, 1))


def test_report_period_single_day():
    p = ReportPeriod(start=date(2025, 9, 15), end=date(2025, 9, 15))
    assert p.length_days == 1


# ---- prior_period: calendar-month aligned ---------------------------------


def test_prior_period_calendar_month():
    """For a full calendar month, prior is the previous calendar month."""
    september = ReportPeriod(start=date(2025, 9, 1), end=date(2025, 9, 30))
    august = prior_period(september)
    assert august.start == date(2025, 8, 1)
    assert august.end == date(2025, 8, 31)


def test_prior_period_calendar_month_crosses_year():
    january = ReportPeriod(start=date(2026, 1, 1), end=date(2026, 1, 31))
    december = prior_period(january)
    assert december.start == date(2025, 12, 1)
    assert december.end == date(2025, 12, 31)


def test_prior_period_calendar_month_leap_year():
    """March 2024 prior is February 2024 (29 days, leap year)."""
    march_2024 = ReportPeriod(start=date(2024, 3, 1), end=date(2024, 3, 31))
    february_2024 = prior_period(march_2024)
    assert february_2024.start == date(2024, 2, 1)
    assert february_2024.end == date(2024, 2, 29)


def test_prior_period_calendar_month_non_leap_year():
    """March 2025 prior is February 2025 (28 days, non-leap)."""
    march_2025 = ReportPeriod(start=date(2025, 3, 1), end=date(2025, 3, 31))
    february_2025 = prior_period(march_2025)
    assert february_2025.start == date(2025, 2, 1)
    assert february_2025.end == date(2025, 2, 28)


# ---- prior_period: arbitrary range -> same length ------------------------


def test_prior_period_arbitrary_range_is_same_length():
    """For a non-calendar-aligned range, prior is same-length."""
    period = ReportPeriod(start=date(2025, 9, 5), end=date(2025, 9, 20))
    assert period.length_days == 16
    prior = prior_period(period)
    assert prior.length_days == 16
    assert prior.end == date(2025, 9, 4)
    assert prior.start == date(2025, 8, 20)


def test_prior_period_partial_month():
    """A partial month is an arbitrary range, not calendar-aligned."""
    period = ReportPeriod(start=date(2025, 9, 1), end=date(2025, 9, 15))
    assert period.length_days == 15
    prior = prior_period(period)
    assert prior.length_days == 15
    assert prior.end == date(2025, 8, 31)
    assert prior.start == date(2025, 8, 17)


def test_prior_period_quarterly_is_same_length():
    """A quarter is not a calendar month; prior is same-length, not prior quarter.

    Q3 2025 (Jul 1 - Sep 30) is 92 days. The prior 92-day period ending
    Jun 30 is Mar 31 - Jun 30 (Mar has 31 days, so the count is:
    1 day of Mar 31 + 30 of Apr + 31 of May + 30 of Jun = 92 days).
    """
    q3 = ReportPeriod(start=date(2025, 7, 1), end=date(2025, 9, 30))
    assert q3.length_days == 92
    prior = prior_period(q3)
    assert prior.length_days == 92
    assert prior.end == date(2025, 6, 30)
    assert prior.start == date(2025, 3, 31)


def test_prior_period_full_year_is_same_length_not_calendar_aligned():
    """A full year is not a calendar month. Prior is 365 days back.

    For the non-leap year 2025 (Jan 1 - Dec 31, 365 days), the prior
    365-day period ending Dec 31 2024 starts Jan 2 2024, because 2024
    is leap (366 days). This is the same-length tradeoff, not
    calendar-year alignment.

    An accountant comparing annual periods usually wants the prior
    *calendar* year (Jan 1 - Dec 31 2024, 366 days). That is what a
    dedicated prior_year function would provide; prior_period does not,
    by design (out of scope for Part 1).
    """
    year = ReportPeriod(start=date(2025, 1, 1), end=date(2025, 12, 31))
    assert year.length_days == 365
    prior = prior_period(year)
    assert prior.length_days == 365
    assert prior.end == date(2024, 12, 31)
    assert prior.start == date(2024, 1, 2)  # 2024 is leap; same-length starts Jan 2


# ---- prior_fiscal_year_end ------------------------------------------------


def test_prior_fiscal_year_end_calendar_year():
    # Mid-year as-of: prior FY end is Dec 31 of previous year
    assert prior_fiscal_year_end(date(2026, 6, 15), 1) == date(2025, 12, 31)
    # January 1: prior FY end is Dec 31 of previous year
    assert prior_fiscal_year_end(date(2026, 1, 1), 1) == date(2025, 12, 31)
    # December 31: prior FY end is Dec 31 of previous year
    assert prior_fiscal_year_end(date(2026, 12, 31), 1) == date(2025, 12, 31)


def test_prior_fiscal_year_end_july_start():
    # July-June fiscal year: FY 2025-26 starts 2025-07-01.
    # Prior FY ends 2025-06-30.
    assert prior_fiscal_year_end(date(2026, 3, 15), 7) == date(2025, 6, 30)
    # As-of before the start month: the "current" fiscal year started
    # in the previous calendar year.
    assert prior_fiscal_year_end(date(2026, 2, 15), 7) == date(2025, 6, 30)


def test_prior_fiscal_year_end_all_start_months():
    """For every start month 1..12, prior_fiscal_year_end returns a date
    one day before the fiscal-year start of as_of's fiscal year.
    """
    as_of = date(2026, 6, 15)
    for m in range(1, 13):
        result = prior_fiscal_year_end(as_of, m)
        if as_of.month >= m:
            fy_start = as_of.replace(month=m, day=1)
        else:
            fy_start = as_of.replace(year=as_of.year - 1, month=m, day=1)
        assert result == fy_start - timedelta(days=1), (
            f"fiscal_year_start_month={m}: expected "
            f"{fy_start - timedelta(days=1)}, got {result}"
        )


def test_prior_fiscal_year_end_invalid_month():
    with pytest.raises(ValueError):
        prior_fiscal_year_end(date(2026, 6, 15), 0)
    with pytest.raises(ValueError):
        prior_fiscal_year_end(date(2026, 6, 15), 13)
