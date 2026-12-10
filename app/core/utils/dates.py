"""Compatibility shim. Pure date helpers moved to sacco_mis_core.dates (s140).

to_local stays here -- it reads TIMEZONE from current_app.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from flask import current_app
from sacco_mis_core.dates import end_of_month, start_of_month, utcnow


def to_local(dt: datetime) -> datetime:
    if dt is None:
        return None
    tz = ZoneInfo(current_app.config.get("TIMEZONE", "Africa/Kampala"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(tz)


__all__ = ["end_of_month", "start_of_month", "to_local", "utcnow"]
