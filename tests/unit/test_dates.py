"""Unit tests for app.core.utils.dates."""

from datetime import UTC, datetime, timezone

import pytest

from app.core.utils.dates import end_of_month, start_of_month, to_local, utcnow


def test_utcnow_is_timezone_aware():
    now = utcnow()
    assert now.tzinfo is not None
    assert now.tzinfo == UTC


def test_utcnow_is_utc():
    now = utcnow()
    assert now.utcoffset().total_seconds() == 0


def test_to_local_converts_to_kampala(app):
    """Africa/Kampala is UTC+3, no DST."""
    with app.app_context():
        utc_dt = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)
        local = to_local(utc_dt)
        assert local.hour == 15  # 12:00 UTC = 15:00 EAT


def test_to_local_handles_none():
    assert to_local(None) is None


def test_to_local_treats_naive_as_utc(app):
    with app.app_context():
        naive = datetime(2026, 1, 15, 12, 0, 0)
        local = to_local(naive)
        assert local.hour == 15


def test_start_of_month():
    dt = datetime(2026, 1, 15, 12, 30, 45, 123456)
    start = start_of_month(dt)
    assert start == datetime(2026, 1, 1, 0, 0, 0, 0)


def test_end_of_month():
    dt = datetime(2026, 1, 15, 12, 30, 45)
    end = end_of_month(dt)
    # End of January is February 1 at midnight
    assert end == datetime(2026, 2, 1, 0, 0, 0, 0)


def test_end_of_month_december():
    dt = datetime(2026, 12, 15)
    end = end_of_month(dt)
    assert end == datetime(2027, 1, 1, 0, 0, 0, 0)
