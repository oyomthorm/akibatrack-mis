"""Unit tests for app.core.utils.validators."""

import pytest

from app.core.utils.validators import (
    is_valid_nin,
    is_valid_slug,
    is_valid_ug_phone,
    normalize_phone,
)

# ---------------------------------------------------------------------------
# NIN — 2 uppercase letters + 7 digits + 3 alphanumeric = 12 chars
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "nin",
    [
        "CM1234567ABC",  # 2 + 7 + 3 = 12 chars
        "CF9876543XYZ",
        "cm1234567abc",  # lowercase accepted (validated upper)
    ],
)
def test_valid_nin_accepted(nin):
    assert is_valid_nin(nin)


@pytest.mark.parametrize(
    "nin",
    [
        "",
        None,
        "CM123456",  # too short
        "CM1234567ABCD",  # too long (4 trailing chars)
        "1M1234567ABC",  # digit as first char
        "CM1234567-AB",  # hyphen not allowed
    ],
)
def test_invalid_nin_rejected(nin):
    assert not is_valid_nin(nin)


# ---------------------------------------------------------------------------
# Phone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+256700000000", "+256700000000"),
        ("256700000000", "+256700000000"),
        ("0700000000", "+256700000000"),
        ("0752 123 456", "+256752123456"),
        ("+256 752 123456", "+256752123456"),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_normalize_phone_none():
    assert normalize_phone(None) is None


@pytest.mark.parametrize(
    "phone",
    [
        "+256700000000",
        "0700000000",
        "256700000000",
    ],
)
def test_valid_ug_phone(phone):
    assert is_valid_ug_phone(phone)


@pytest.mark.parametrize(
    "phone",
    [
        "",
        None,
        "12345",  # too short
        "+254700000000",  # Kenya
        "+256200000000",  # wrong prefix after 256
    ],
)
def test_invalid_ug_phone(phone):
    assert not is_valid_ug_phone(phone)


# ---------------------------------------------------------------------------
# Slug — minimum 3 chars
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "slug",
    [
        "abc",  # minimum 3 chars
        "acme",
        "acme-sacco",
        "kasese2",
    ],
)
def test_valid_slug(slug):
    assert is_valid_slug(slug)


@pytest.mark.parametrize(
    "slug",
    [
        "",
        "A",
        "a1",  # too short (2 chars)
        "-acme",  # leading hyphen
        "acme-",  # trailing hyphen
        "Acme",  # uppercase
        "acme sacco",  # space
        "a" * 41,  # too long
    ],
)
def test_invalid_slug(slug):
    assert not is_valid_slug(slug)
