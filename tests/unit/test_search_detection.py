"""Pure unit tests for search-field detection (Phase 2 Part 7).

No app context, no database. Runs in milliseconds.
"""

from __future__ import annotations

import pytest

from app.tenants.members.services.search_service import (
    SearchService,
)


@pytest.mark.parametrize(
    "q,expected",
    [
        # Empty → name (caller treats as no query).
        ("", "name"),
        ("   ", "name"),
        # Member number prefix.
        ("MBR-2026-000001", "member_no"),
        ("mbr-2026-000001", "member_no"),
        ("MBR-2026-", "member_no"),
        ("MBR-2026", "member_no"),
        # NIN.
        ("CM1234567890AB", "nin"),
        ("cm1234567890ab", "nin"),
        ("CF1234567890AB", "nin"),
        ("CM 1234 5678 90AB", "nin"),
        # Phone: various accepted shapes.
        ("0772123456", "phone"),
        ("772123456", "phone"),
        ("256772123456", "phone"),
        ("+256772123456", "phone"),
        ("+256 772 123 456", "phone"),
        ("0772-123-456", "phone"),
        ("+256-772-123-456", "phone"),
        # Not a phone: too few digits.
        ("12345", "name"),
        # Not a phone: too many digits.
        ("07721234567890", "name"),
        # Not a phone: contains letters.
        ("0772abc", "name"),
        ("call 0772123456", "name"),
        # Names.
        ("jane", "name"),
        ("jane nakato", "name"),
        ("nakato jane", "name"),
        ("Nakato", "name"),
        ("O'Brien", "name"),
        ("Nakato-Smith", "name"),
        # Near-miss NIN: wrong length, so falls through to name.
        ("CM1234", "name"),
        ("CM1234567890", "name"),
    ],
)
def test_detect_field(q, expected):
    assert SearchService.detect_field(q) == expected
