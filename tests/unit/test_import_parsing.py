"""Pure unit tests for bulk-import parsing helpers."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.tenants.members.services.import_service import (
    missing_required_columns,
    normalize_header,
    parse_date,
)

# ---------------------------------------------------------------------------
# normalize_header
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("First Name", "first_name"),
        ("first_name", "first_name"),
        ("FIRST NAME", "first_name"),
        (" Date Of Birth ", "date_of_birth"),
        ("phone", "phone"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_header(raw, expected):
    assert normalize_header(raw) == expected


# ---------------------------------------------------------------------------
# missing_required_columns
# ---------------------------------------------------------------------------


def test_missing_required_columns_none():
    headers = ["first_name", "last_name", "date_of_birth", "phone"]
    assert missing_required_columns(headers) == set()


def test_missing_required_columns_some():
    headers = ["first_name", "phone"]
    missing = missing_required_columns(headers)
    assert missing == {"last_name", "date_of_birth"}


def test_missing_required_columns_all():
    missing = missing_required_columns([])
    assert missing == {
        "first_name",
        "last_name",
        "date_of_birth",
        "phone",
    }


def test_missing_required_columns_tolerant_of_case_and_spaces():
    headers = ["First Name", "Last Name", "Date Of Birth", "PHONE"]
    assert missing_required_columns(headers) == set()


# ---------------------------------------------------------------------------
# parse_date
# ---------------------------------------------------------------------------


def test_parse_date_iso():
    assert parse_date("1990-05-14") == date(1990, 5, 14)


def test_parse_date_dmy_slash():
    assert parse_date("14/05/1990") == date(1990, 5, 14)


def test_parse_date_dmy_dash():
    assert parse_date("14-05-1990") == date(1990, 5, 14)


def test_parse_date_datetime():
    assert parse_date(datetime(1990, 5, 14, 9, 0)) == date(1990, 5, 14)


def test_parse_date_date():
    assert parse_date(date(1990, 5, 14)) == date(1990, 5, 14)


def test_parse_date_empty():
    assert parse_date(None) is None
    assert parse_date("") is None
    assert parse_date("   ") is None


def test_parse_date_invalid():
    assert parse_date("not a date") is None
    assert parse_date("1990/05/14") is None
    assert parse_date("32/01/1990") is None
