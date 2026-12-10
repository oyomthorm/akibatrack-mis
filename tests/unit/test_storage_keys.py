"""Pure unit tests for storage key construction (ADR-0022 §D2).

No app context, no database. Runs in milliseconds.
"""

from __future__ import annotations

import re

import pytest

from app.core.storage import (
    build_key,
    extension_for_content_type,
)

UUID_HEX = re.compile(r"^[0-9a-f]{32}$")


# ---------------------------------------------------------------------------
# build_key — shape
# ---------------------------------------------------------------------------


def test_build_key_shape():
    key = build_key(42, 1234, "nin_card", "application/pdf")
    parts = key.split("/")
    assert len(parts) == 6
    assert parts[0] == "tenant"
    assert parts[1] == "42"
    assert parts[2] == "member"
    assert parts[3] == "1234"
    assert parts[4] == "nin_card"
    assert parts[5].endswith(".pdf")
    assert UUID_HEX.match(parts[5][:-4])


def test_build_key_unique_per_call():
    k1 = build_key(1, 1, "photo", "image/jpeg")
    k2 = build_key(1, 1, "photo", "image/jpeg")
    assert k1 != k2


def test_build_key_accepts_explicit_uuid():
    token = "a" * 32
    key = build_key(
        1,
        1,
        "photo",
        "image/jpeg",
        uuid_hex=token,
    )
    assert key.endswith(f"/{token}.jpg")


def test_build_key_lowercases_kind():
    key = build_key(1, 1, "PHOTO", "image/jpeg")
    assert "/photo/" in key


def test_build_key_rejects_nonpositive_ids():
    with pytest.raises(ValueError):
        build_key(0, 1, "photo", "image/jpeg")
    with pytest.raises(ValueError):
        build_key(1, 0, "photo", "image/jpeg")
    with pytest.raises(ValueError):
        build_key(-1, 1, "photo", "image/jpeg")


def test_build_key_rejects_bad_kind():
    with pytest.raises(ValueError):
        build_key(1, 1, "not a kind", "image/jpeg")
    with pytest.raises(ValueError):
        build_key(1, 1, "photo/../../etc", "image/jpeg")


# ---------------------------------------------------------------------------
# extension_for_content_type
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mime,expected",
    [
        ("image/jpeg", "jpg"),
        ("image/jpg", "jpg"),
        ("image/png", "png"),
        ("application/pdf", "pdf"),
        ("IMAGE/PNG", "png"),
        ("unknown/type", "bin"),
        ("", "bin"),
        (None, "bin"),
    ],
)
def test_extension_for_content_type(mime, expected):
    assert extension_for_content_type(mime) == expected
