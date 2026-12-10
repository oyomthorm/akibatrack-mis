"""Forward period arithmetic for the regulatory dashboard (Part 1e).

Given a cadence and today's date, compute the most recently completed
period's end date. The dashboard uses this to answer "which filing is
due next" -- i.e. the most recent period that MUST be filed by now.

Fiscal year assumption: calendar year (fiscal_year_start_month = 1).
All seed rows in SEED_ROWS use calendar year; if a tenant later sets a
non-calendar FY start, extend most_recent_period_end with the parameter.

Cadence semantics (from S.I. 51/2020):
  - monthly:   the previous calendar month
  - quarterly: the most recent fully-completed calendar quarter
  - annual:    the most recent fully-completed fiscal year (Dec 31)
"""

from __future__ import annotations

from datetime import date, timedelta


def most_recent_period_end(cadence: str, today: date) -> date:
    """Last day of the most recent COMPLETED period for the cadence.

    Pure function. Uses calendar-year boundaries for annual (fiscal
    year assumption documented in module docstring).
    """
    if cadence == "monthly":
        # Last day of previous calendar month
        return date(today.year, today.month, 1) - timedelta(days=1)

    if cadence == "quarterly":
        # Quarter containing today; return last day of PREVIOUS quarter
        current_q_start_month = ((today.month - 1) // 3) * 3 + 1
        return date(today.year, current_q_start_month, 1) - timedelta(days=1)

    if cadence == "annual":
        # Last day of previous calendar year, unless today IS the last day
        if today.month == 12 and today.day == 31:
            return today
        return date(today.year - 1, 12, 31)

    raise ValueError(f"unknown cadence {cadence!r}")
