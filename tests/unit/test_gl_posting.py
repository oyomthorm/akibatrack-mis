"""Pure unit tests for the GL line-validation helpers (ADR-0028).

No app context, no database. Tests only the arithmetic and
validation logic in `app/tenants/accounting/services/gl_service.py`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.tenants.accounting.services.gl_service import (
    GLError,
    invert_lines,
    to_amount,
    validate_lines,
)

# ---------------------------------------------------------------------------
# to_amount
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, Decimal("0.00")),
        (0, Decimal("0.00")),
        (100, Decimal("100.00")),
        ("100.00", Decimal("100.00")),
        ("100", Decimal("100.00")),
        (Decimal("100.00"), Decimal("100.00")),
        (100.004, Decimal("100.00")),  # rounds down
        (100.005, Decimal("100.01")),  # rounds half up
        (100.014, Decimal("100.01")),
        (100.015, Decimal("100.02")),
        ("100.10", Decimal("100.10")),
        (" 100.00 ", Decimal("100.00")),
    ],
)
def test_to_amount_accepts(raw, expected):
    assert to_amount(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "not a number",
        "abc",
        float("nan"),
        float("inf"),
        object(),
    ],
)
def test_to_amount_rejects(raw):
    with pytest.raises(GLError) as exc:
        to_amount(raw)
    assert exc.value.code == "invalid_amount"


# ---------------------------------------------------------------------------
# validate_lines — happy path
# ---------------------------------------------------------------------------


def test_two_line_balanced_entry():
    lines = [
        {"code": "1010", "debit": "150000.00"},
        {"code": "2010", "credit": "150000.00"},
    ]
    d, c = validate_lines(lines)
    assert d == Decimal("150000.00")
    assert c == Decimal("150000.00")


def test_three_line_balanced_entry():
    lines = [
        {"code": "1010", "debit": "100000.00"},
        {"code": "2020", "credit": "90000.00"},
        {"code": "4030", "credit": "10000.00"},
    ]
    d, c = validate_lines(lines)
    assert d == Decimal("100000.00")
    assert c == Decimal("100000.00")


def test_amounts_can_be_int():
    lines = [
        {"code": "1010", "debit": 100},
        {"code": "2010", "credit": 100},
    ]
    d, c = validate_lines(lines)
    assert d == Decimal("100.00")


def test_codes_with_whitespace_are_accepted():
    lines = [
        {"code": "  1010  ", "debit": "100.00"},
        {"code": " 2010", "credit": "100.00"},
    ]
    validate_lines(lines)


def test_amounts_round_consistently():
    lines = [
        {"code": "1010", "debit": "100.005"},
        {"code": "2010", "credit": "100.005"},
    ]
    d, c = validate_lines(lines)
    assert d == Decimal("100.01")
    assert c == Decimal("100.01")


def test_missing_keys_default_to_zero():
    lines = [
        {"code": "1010", "debit": "100.00"},
        {"code": "2010", "credit": "100.00", "extra_field": "ignored"},
    ]
    validate_lines(lines)


# ---------------------------------------------------------------------------
# validate_lines — rejections
# ---------------------------------------------------------------------------


def test_single_line_rejected():
    with pytest.raises(GLError) as exc:
        validate_lines([{"code": "1010", "debit": "100.00"}])
    assert exc.value.code == "insufficient_lines"


def test_empty_list_rejected():
    with pytest.raises(GLError) as exc:
        validate_lines([])
    assert exc.value.code == "insufficient_lines"


def test_not_a_list_rejected():
    with pytest.raises(GLError) as exc:
        validate_lines("not a list")
    assert exc.value.code == "insufficient_lines"


def test_unbalanced_rejected():
    lines = [
        {"code": "1010", "debit": "100.00"},
        {"code": "2010", "credit": "99.99"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "unbalanced_entry"


def test_zero_line_rejected():
    lines = [
        {"code": "1010", "debit": "0.00"},
        {"code": "2010", "credit": "100.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "line_0_zero"


def test_negative_rejected():
    lines = [
        {"code": "1010", "debit": "-100.00"},
        {"code": "2010", "credit": "-100.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "line_0_negative"


def test_both_sides_rejected():
    lines = [
        {"code": "1010", "debit": "100.00", "credit": "50.00"},
        {"code": "2010", "credit": "50.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "line_0_both_sides"


def test_missing_code_rejected():
    lines = [
        {"code": "", "debit": "100.00"},
        {"code": "2010", "credit": "100.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "line_0_missing_code"


def test_none_code_rejected():
    lines = [
        {"code": None, "debit": "100.00"},
        {"code": "2010", "credit": "100.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "line_0_missing_code"


def test_non_dict_line_rejected():
    with pytest.raises(GLError) as exc:
        validate_lines(["not a dict", {"code": "2010", "credit": "100"}])
    assert exc.value.code == "line_0_not_a_dict"


def test_invalid_amount_rejected():
    lines = [
        {"code": "1010", "debit": "not a number"},
        {"code": "2010", "credit": "100.00"},
    ]
    with pytest.raises(GLError) as exc:
        validate_lines(lines)
    assert exc.value.code == "invalid_amount"


# ---------------------------------------------------------------------------
# invert_lines
# ---------------------------------------------------------------------------


def test_invert_two_lines():
    lines = [
        {"code": "1010", "debit": "100.00"},
        {"code": "2010", "credit": "100.00"},
    ]
    inv = invert_lines(lines)
    assert inv[0] == {
        "code": "1010",
        "debit": Decimal("0.00"),
        "credit": Decimal("100.00"),
    }
    assert inv[1] == {
        "code": "2010",
        "debit": Decimal("100.00"),
        "credit": Decimal("0.00"),
    }


def test_invert_three_lines():
    lines = [
        {"code": "1010", "debit": "100.00"},
        {"code": "2020", "credit": "60.00"},
        {"code": "4030", "credit": "40.00"},
    ]
    inv = invert_lines(lines)
    assert inv[0]["credit"] == Decimal("100.00")
    assert inv[0]["debit"] == Decimal("0.00")
    assert inv[1]["debit"] == Decimal("60.00")
    assert inv[1]["credit"] == Decimal("0.00")
    assert inv[2]["debit"] == Decimal("40.00")
    assert inv[2]["credit"] == Decimal("0.00")


def test_inverted_lines_are_balanced():
    lines = [
        {"code": "1010", "debit": "100.00"},
        {"code": "2010", "credit": "100.00"},
    ]
    inv = invert_lines(lines)
    # validate_lines accepts the inverted list.
    d, c = validate_lines(inv)
    assert d == Decimal("100.00")
    assert c == Decimal("100.00")


def test_invert_double_inverts_to_original():
    lines = [
        {"code": "1010", "debit": "150.00"},
        {"code": "2010", "credit": "100.00"},
        {"code": "4030", "credit": "50.00"},
    ]
    inv_inv = invert_lines(invert_lines(lines))
    for a, b in zip(lines, inv_inv, strict=False):
        assert a["code"] == b["code"]
        assert to_amount(a.get("debit")) == b["debit"]
        assert to_amount(a.get("credit")) == b["credit"]


def test_invert_preserves_code_order():
    lines = [
        {"code": "A", "debit": "1.00"},
        {"code": "B", "credit": "1.00"},
        {"code": "C", "debit": "1.00"},
        {"code": "D", "credit": "1.00"},
    ]
    # Note: this input is unbalanced. invert_lines does not validate.
    inv = invert_lines(lines)
    assert [l["code"] for l in inv] == ["A", "B", "C", "D"]
