"""Pure date helpers (Phase C extraction, s140).

Stdlib + dateutil. Flask-coupled to_local stays in
app/core/utils/dates.py -- it reads TIMEZONE from current_app.
"""

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Return the current UTC time as a timezone-aware datetime."""
    return datetime.now(UTC)


def start_of_month(dt: datetime) -> datetime:
    return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def end_of_month(dt: datetime) -> datetime:
    from dateutil.relativedelta import relativedelta

    return start_of_month(dt) + relativedelta(months=1)


__all__ = ["end_of_month", "start_of_month", "utcnow"]
