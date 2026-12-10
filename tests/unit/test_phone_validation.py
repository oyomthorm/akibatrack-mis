"""Pure unit tests for phone validation (ADR-0006, docs/04 §5.5).

No app context, no database. Runs in milliseconds.
"""

from __future__ import annotations

import pytest

from app.tenants.members.services.kyc_service import (
    KycError,
    KycService,
)

# ---------------------------------------------------------------------------
# Accepted forms
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Local mobile, various spellings.
        ("0772123456", "+256772123456"),
        ("772123456", "+256772123456"),
        ("256772123456", "+256772123456"),
        ("+256772123456", "+256772123456"),
        ("+256 772 123 456", "+256772123456"),
        ("+256-772-123-456", "+256772123456"),
        ("  0772123456  ", "+256772123456"),
        # Other mobile prefixes.
        ("0700123456", "+256700123456"),
        ("0752123456", "+256752123456"),
        ("0788123456", "+256788123456"),
        ("0799123456", "+256799123456"),
        # Landline.
        ("0312123456", "+256312123456"),
        ("0412123456", "+256412123456"),
    ],
)
def test_verify_phone_accepts(raw, expected):
    ok, reason = KycService.verify_phone(raw)
    assert ok is True, f"{raw!r} -> {reason!r}"
    assert reason is None
    assert KycService.normalize_phone(raw) == expected


# ---------------------------------------------------------------------------
# Rejected forms
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected_reason",
    [
        (None, "phone_missing"),
        ("", "phone_missing"),
        ("abc", "phone_no_digits"),
        ("+", "phone_no_digits"),
        # Wrong length.
        ("077212345", "phone_wrong_length"),  # 9 digits local
        ("07721234567", "phone_wrong_length"),  # 11 digits local
        ("+25677212345", "phone_wrong_length"),  # 8 national digits
        ("+2567721234567", "phone_wrong_length"),  # 10 national digits
        # Wrong prefix.
        ("0272123456", "phone_invalid_prefix"),
        ("0572123456", "phone_invalid_prefix"),
        ("+256200123456", "phone_invalid_prefix"),
        ("+256600123456", "phone_invalid_prefix"),
    ],
)
def test_verify_phone_rejects(raw, expected_reason):
    ok, reason = KycService.verify_phone(raw)
    assert ok is False, f"{raw!r} unexpectedly accepted"
    assert reason == expected_reason


# ---------------------------------------------------------------------------
# normalize_phone raises on invalid input
# ---------------------------------------------------------------------------


def test_normalize_phone_raises_on_invalid():
    with pytest.raises(KycError) as exc:
        KycService.normalize_phone("12345")
    assert exc.value.code == "phone_invalid"


def test_normalize_phone_raises_on_empty():
    with pytest.raises(KycError):
        KycService.normalize_phone("")


# ---------------------------------------------------------------------------
# NIN regression — the same module must still pass the Part 3 cases
# ---------------------------------------------------------------------------


def test_nin_still_validates():
    assert KycService.verify_nin("CM1234567890AB") == (True, None)
    ok, reason = KycService.verify_nin("XX1234567890AB")
    assert ok is False
    assert reason == "invalid_format"
