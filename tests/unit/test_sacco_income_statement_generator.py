"""Unit tests for the sacco.income_statement generator (Form 6).

Pure tests: build_income_statement_body, reconcile, _fmt are exercised
with controlled flat {GL code: amount} dicts. No DB. Integration tests
live in tests/integration/test_sacco_income_statement_pipeline.py.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_income_statement import (
    _extract_flat,
    _fmt,
    build_income_statement_body,
    reconcile,
)
from app.tenants.regulatory.service import RegulatoryError

_Z = Decimal("0")


class _FakeLine:
    def __init__(self, code, amount):
        self.code = code
        self.amount = amount


class _FakeSection:
    def __init__(self, lines):
        self.lines = tuple(lines)


class _FakeColumn:
    def __init__(self, sections, net_income):
        self.sections = tuple(sections)
        self.net_income = net_income


class _FakeStatement:
    def __init__(self, current):
        self.current = current


# ------------------------------------------------------------- empty


class TestEmpty:
    def test_empty_produces_all_zero(self):
        body = build_income_statement_body({})
        for key in (
            "2.1_interest_on_portfolio",
            "2.2_fees_commission",
            "2_subtotal",
            "3.4_other_operative_income",
            "3_subtotal",
            "4.2_interest_on_deposits",
            "4_subtotal",
            "5_net_financial_income",
            "6.1_provision",
            "6.2_recovered",
            "6_subtotal_net",
            "7.1_personal",
            "7.5_administration",
            "7_subtotal",
            "8_net_operating_income",
            "10_profit_before_tax",
            "12_net_income_after_tax",
            "14_net_income",
        ):
            assert body[key] == "0.00", key


# ------------------------------------------------------------- section 2


class TestSection2:
    def test_line_2_1_from_4000(self):
        body = build_income_statement_body({"4000": Decimal("1000")})
        assert body["2.1_interest_on_portfolio"] == "1000.00"
        assert body["2_subtotal"] == "1000.00"

    def test_line_2_2_from_4010(self):
        body = build_income_statement_body({"4010": Decimal("50")})
        assert body["2.2_fees_commission"] == "50.00"

    def test_2_subtotal_sums(self):
        body = build_income_statement_body(
            {
                "4000": Decimal("1000"),
                "4010": Decimal("50"),
            }
        )
        assert body["2_subtotal"] == "1050.00"


# ------------------------------------------------------------- section 3


class TestSection3:
    def test_line_3_4_from_4020_and_4030(self):
        body = build_income_statement_body(
            {
                "4020": Decimal("30"),
                "4030": Decimal("5"),
            }
        )
        assert body["3.4_other_operative_income"] == "35.00"
        assert body["3_subtotal"] == "35.00"


# ------------------------------------------------------------- section 4


class TestSection4:
    def test_line_4_2_from_5000(self):
        body = build_income_statement_body({"5000": Decimal("200")})
        assert body["4.2_interest_on_deposits"] == "200.00"
        assert body["4_subtotal"] == "200.00"


# ------------------------------------------------------------- line 5


class TestSection5:
    def test_line_5_net_financial_income(self):
        body = build_income_statement_body(
            {
                "4000": Decimal("1000"),
                "4010": Decimal("50"),
                "4020": Decimal("30"),
                "5000": Decimal("200"),
            }
        )
        # 1000 + 50 + 30 - 200 = 880
        assert body["5_net_financial_income"] == "880.00"


# ------------------------------------------------------------- section 6


class TestSection6:
    def test_line_6_1_from_5030(self):
        body = build_income_statement_body({"5030": Decimal("100")})
        assert body["6.1_provision"] == "100.00"

    def test_line_6_2_from_5060(self):
        body = build_income_statement_body({"5060": Decimal("20")})
        assert body["6.2_recovered"] == "20.00"

    def test_line_6_subtotal_net(self):
        body = build_income_statement_body(
            {
                "5030": Decimal("100"),
                "5060": Decimal("20"),
            }
        )
        assert body["6_subtotal_net"] == "80.00"


# ------------------------------------------------------------- section 7


class TestSection7:
    def test_line_7_1_from_5010(self):
        body = build_income_statement_body({"5010": Decimal("300")})
        assert body["7.1_personal"] == "300.00"

    def test_line_7_5_administration_sums(self):
        body = build_income_statement_body(
            {
                "5020": Decimal("50"),
                "5040": Decimal("10"),
                "5051": Decimal("5"),
                "5050": Decimal("2"),
            }
        )
        assert body["7.5_administration"] == "67.00"

    def test_line_7_subtotal(self):
        body = build_income_statement_body(
            {
                "5010": Decimal("300"),
                "5020": Decimal("50"),
            }
        )
        assert body["7_subtotal"] == "350.00"


# ------------------------------------------------------------- line 8


class TestSection8:
    def test_line_8_net_operating_income(self):
        body = build_income_statement_body(
            {
                "4000": Decimal("1000"),
                "5000": Decimal("200"),
                "5030": Decimal("100"),
                "5060": Decimal("20"),
                "5010": Decimal("300"),
            }
        )
        # 5 = 1000 - 200 = 800
        # 6.net = 100 - 20 = 80
        # 7 = 300
        # 8 = 800 - 80 - 300 = 420
        assert body["5_net_financial_income"] == "800.00"
        assert body["6_subtotal_net"] == "80.00"
        assert body["7_subtotal"] == "300.00"
        assert body["8_net_operating_income"] == "420.00"


# ------------------------------------------------------------- line 9-14


class TestLaterSections:
    def test_later_sections_zero_and_14_equals_8(self):
        body = build_income_statement_body(
            {
                "4000": Decimal("1000"),
                "5000": Decimal("200"),
            }
        )
        # 8 = 5 = 800, then 10 = 8, 12 = 10, 14 = 12 (all zero after)
        assert body["9_subtotal_net"] == "0.00"
        assert body["10_profit_before_tax"] == body["8_net_operating_income"]
        assert body["12_net_income_after_tax"] == body["10_profit_before_tax"]
        assert body["14_net_income"] == body["12_net_income_after_tax"]
        assert body["14_net_income"] == "800.00"


# ------------------------------------------------------------- rounding


class TestRounding:
    def test_rounding_half_up(self):
        # 0.005 rounds half-up to 0.01
        body = build_income_statement_body({"4010": Decimal("0.005")})
        assert body["2.2_fees_commission"] == "0.01"


# ------------------------------------------------------------- misc


class TestMisc:
    def test_unknown_codes_ignored(self):
        body = build_income_statement_body({"9999": Decimal("1000")})
        assert body["14_net_income"] == "0.00"

    def test_zero_and_missing_equivalent(self):
        b1 = build_income_statement_body({})
        b2 = build_income_statement_body(
            {
                "4000": _Z,
                "4010": _Z,
                "4020": _Z,
                "4030": _Z,
                "5000": _Z,
                "5030": _Z,
                "5060": _Z,
                "5010": _Z,
                "5020": _Z,
                "5040": _Z,
                "5051": _Z,
                "5050": _Z,
            }
        )
        for key in b1:
            assert b1[key] == b2[key], key


# ------------------------------------------------------------- invariant


class TestLine14Invariant:
    def test_line_14_matches_adr_arithmetic(self):
        flat = {
            "4000": Decimal("1000"),
            "5000": Decimal("200"),
            "4010": Decimal("50"),
            "4020": Decimal("30"),
            "4030": Decimal("5"),
            "5060": Decimal("20"),
            "5010": Decimal("300"),
            "5020": Decimal("50"),
            "5040": Decimal("10"),
            "5051": Decimal("5"),
            "5050": Decimal("2"),
            "5030": Decimal("100"),
        }
        body = build_income_statement_body(flat)
        # ADR-0041 net income:
        #   (4000 - 5000) + (4010 + 4020 + 5060 + 4030)
        #   - (5010 + 5020 + 5030 + 5040 + 5051 + 5050)
        # = (1000 - 200) + (50 + 30 + 20 + 5) - (300 + 50 + 100 + 10 + 5 + 2)
        # = 800 + 105 - 467 = 438
        assert body["14_net_income"] == "438.00"


# ------------------------------------------------------------- reconcile


class TestReconcile:
    def test_reconcile_happy_path(self):
        # ADR net income of 800 matches Form 6 line 14 of 800
        current = _FakeColumn(
            sections=[
                _FakeSection([_FakeLine("4000", Decimal("1000"))]),
                _FakeSection([_FakeLine("5000", Decimal("200"))]),
            ],
            net_income=Decimal("800"),
        )
        stmt = _FakeStatement(current=current)
        body = build_income_statement_body(
            {
                "4000": Decimal("1000"),
                "5000": Decimal("200"),
            }
        )
        # No exception
        reconcile(stmt, body)

    def test_reconcile_mismatch_raises(self):
        current = _FakeColumn(
            sections=[],
            net_income=Decimal("999"),  # does not match body line 14
        )
        stmt = _FakeStatement(current=current)
        body = build_income_statement_body({})
        with pytest.raises(RegulatoryError) as exc:
            reconcile(stmt, body)
        assert exc.value.code == "form6_reconciliation_failure"
