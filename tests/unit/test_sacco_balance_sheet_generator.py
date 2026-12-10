"""Unit tests for the sacco.balance_sheet generator (Form 5).

Pure tests: build_balance_sheet_body and reconcile are exercised with
minimal duck-typed BalanceSheetColumn stand-ins. No DB. Integration
tests live in tests/integration/test_sacco_balance_sheet_pipeline.py.
"""

from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_balance_sheet import (
    _extract_computed_equity,
    _flatten_column,
    _fmt,
    build_balance_sheet_body,
    reconcile,
)
from app.tenants.regulatory.service import RegulatoryError

_Z = Decimal("0")


class _FakeLine:
    def __init__(self, code, amount, contra=False):
        self.code = code
        self.amount = amount
        self.contra = contra


class _FakeSection:
    def __init__(self, lines):
        self.lines = tuple(lines)


class _FakeColumn:
    def __init__(self, asset_sections, liabilities, equity):
        self.asset_sections = tuple(asset_sections)
        self.liabilities = liabilities
        self.equity = equity
        self.total_assets = sum(
            (ln.amount for sec in asset_sections for ln in sec.lines),
            start=_Z,
        )
        self.total_liabilities = sum(
            (ln.amount for ln in liabilities.lines),
            start=_Z,
        )
        self.total_equity = sum(
            (ln.amount for ln in equity.lines),
            start=_Z,
        )
        self.total_liabilities_and_equity = self.total_liabilities + self.total_equity


_ASSET_BY_SECTION = {
    "ca": ("1000", "1010", "1020", "1050"),
    "lp": ("1100", "1110", "1090"),
    "fa": ("1200",),
}
_LIABS = ("2000", "2010", "2020", "2030", "2050")
_EQUITY = ("3000",)


def _make_column(flat, computed=Decimal("0")):
    """Build a fake column from {code: amount} plus computed equity."""

    def _section(codes):
        return _FakeSection(
            [_FakeLine(c, flat.get(c, _Z), contra=(c == "1090")) for c in codes if c in flat]
        )

    asset_sections = [
        _section(_ASSET_BY_SECTION["ca"]),
        _section(_ASSET_BY_SECTION["lp"]),
        _section(_ASSET_BY_SECTION["fa"]),
    ]
    liabilities = _FakeSection([_FakeLine(c, flat.get(c, _Z)) for c in _LIABS if c in flat])
    equity_lines = [_FakeLine(c, flat.get(c, _Z)) for c in _EQUITY if c in flat]
    equity_lines.append(_FakeLine("", computed))
    equity = _FakeSection(equity_lines)
    return _FakeColumn(
        asset_sections=asset_sections,
        liabilities=liabilities,
        equity=equity,
    )


# --------------------------------------------------------------- empty


class TestEmpty:
    def test_empty_produces_zero_body(self):
        col = _make_column({})
        body = build_balance_sheet_body(col)
        for key in (
            "1.1_cash_in_hand",
            "1.2_cash_at_bank",
            "4.1_gross_loan_portfolio",
            "4.2_allowance_loan_loss",
            "7_saving_deposits",
            "11_share_capital",
            "13.1_prior_year_retained",
            "13.2_current_year_surplus",
            "total_assets",
            "total_liabilities",
            "total_equity",
            "difference",
        ):
            assert body[key] == "0.00", key


# --------------------------------------------------------------- section 1


class TestAssetsSection1:
    def test_cash_in_hand_from_1000(self):
        col = _make_column({"1000": Decimal("1500")})
        body = build_balance_sheet_body(col)
        assert body["1.1_cash_in_hand"] == "1500.00"
        assert body["1_subtotal"] == "1500.00"

    def test_cash_at_bank_sums_1010_1020_1050(self):
        col = _make_column(
            {
                "1010": Decimal("1000"),
                "1020": Decimal("300"),
                "1050": Decimal("200"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["1.2_cash_at_bank"] == "1500.00"


# --------------------------------------------------------------- section 4


class TestAssetsSection4:
    def test_gross_portfolio_sums_1100_1110(self):
        col = _make_column(
            {
                "1100": Decimal("10000"),
                "1110": Decimal("200"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["4.1_gross_loan_portfolio"] == "10200.00"

    def test_allowance_is_negated_contra(self):
        # 1090 is a contra-asset: raw is negative (credit balance).
        # Display as positive "Less:" amount.
        col = _make_column(
            {
                "1100": Decimal("10000"),
                "1090": Decimal("-500"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["4.2_allowance_loan_loss"] == "500.00"
        assert body["4_net_loan_portfolio"] == "9500.00"

    def test_abnormal_positive_contra(self):
        # Over-provision reversal: 1090 has a debit balance. -raw is
        # negative in that case, which is arithmetically correct.
        col = _make_column(
            {
                "1100": Decimal("10000"),
                "1090": Decimal("100"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["4.2_allowance_loan_loss"] == "-100.00"
        assert body["4_net_loan_portfolio"] == "10100.00"


# --------------------------------------------------------------- section 6


class TestAssetsSection6:
    def test_fixed_assets_from_1200(self):
        col = _make_column({"1200": Decimal("500")})
        body = build_balance_sheet_body(col)
        assert body["6.2_property_equipment"] == "500.00"
        assert body["6_subtotal"] == "500.00"


# --------------------------------------------------------------- liabilities


class TestLiabilities:
    def test_member_savings_into_line_7(self):
        col = _make_column({"2000": Decimal("800")})
        body = build_balance_sheet_body(col)
        assert body["7_saving_deposits"] == "800.00"

    def test_interest_payable_and_credits_into_line_8(self):
        col = _make_column(
            {
                "2020": Decimal("50"),
                "2050": Decimal("30"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["8_short_term_deposits"] == "80.00"

    def test_dividends_payable_into_line_10_2(self):
        col = _make_column({"2030": Decimal("500")})
        body = build_balance_sheet_body(col)
        assert body["10.2_dividends_payable"] == "500.00"


# --------------------------------------------------------------- equity


class TestEquityShareCapital:
    def test_2010_reclassified_to_line_11(self):
        # 2010 is ADR-classified as a liability but moves to
        # UMRA Form 5 line 11 (Share Capital).
        col = _make_column(
            {
                "1000": Decimal("500"),
                "2010": Decimal("500"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["11_share_capital"] == "500.00"
        assert body["total_equity"] == "500.00"
        # 2010 does not appear in any liabilities line
        assert body["7_saving_deposits"] == "0.00"
        assert body["8_short_term_deposits"] == "0.00"


class TestEquityRetained:
    def test_3000_into_line_13_1(self):
        col = _make_column({"3000": Decimal("200")})
        body = build_balance_sheet_body(col)
        assert body["13.1_prior_year_retained"] == "200.00"

    def test_computed_into_line_13_2(self):
        col = _make_column({}, computed=Decimal("150"))
        body = build_balance_sheet_body(col)
        assert body["13.2_current_year_surplus"] == "150.00"
        assert body["13_retained_earnings"] == "150.00"


# --------------------------------------------------------------- balance


class TestBalanceCheck:
    def test_balanced_column_difference_zero(self):
        col = _make_column(
            {
                "1000": Decimal("1500"),
                "2000": Decimal("1000"),
                "2010": Decimal("500"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["total_assets"] == "1500.00"
        assert body["total_liabilities"] == "1000.00"
        assert body["total_equity"] == "500.00"
        assert body["total_liabilities_equity"] == "1500.00"
        assert body["difference"] == "0.00"

    def test_unbalanced_column_shows_difference(self):
        # Fake column where assets != L+E (shouldn't happen in real
        # service, but ensures the arithmetic surfaces the mismatch).
        col = _make_column(
            {
                "1000": Decimal("1500"),
                "2000": Decimal("1000"),
            }
        )
        body = build_balance_sheet_body(col)
        assert body["total_assets"] == "1500.00"
        assert body["total_liabilities_equity"] == "1000.00"
        assert body["difference"] == "500.00"


# --------------------------------------------------------------- reconcile


class TestReconcile:
    def test_reconcile_happy_path(self):
        col = _make_column(
            {
                "1000": Decimal("1500"),
                "2000": Decimal("1000"),
                "2010": Decimal("500"),
            }
        )
        body = build_balance_sheet_body(col)
        # No exception
        reconcile(col, body)

    def test_reconcile_assets_mismatch_raises(self):
        col = _make_column({"1000": Decimal("1500")})
        body = build_balance_sheet_body(col)
        # Force a mismatch by editing the body
        body["total_assets"] = "9999.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile(col, body)
        assert exc.value.code == "form5_assets_mismatch"

    def test_reconcile_le_mismatch_raises(self):
        col = _make_column({"1000": Decimal("1500")})
        body = build_balance_sheet_body(col)
        body["total_liabilities_equity"] = "9999.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile(col, body)
        assert exc.value.code == "form5_reconciliation_failure"


# --------------------------------------------------------------- misc


class TestRounding:
    def test_rounding_half_up(self):
        col = _make_column({"1000": Decimal("0.005")})
        body = build_balance_sheet_body(col)
        assert body["1.1_cash_in_hand"] == "0.01"


class TestLineIsolation:
    def test_2010_not_in_liability_lines(self):
        col = _make_column({"2010": Decimal("500")})
        body = build_balance_sheet_body(col)
        assert body["7_saving_deposits"] == "0.00"
        assert body["8_short_term_deposits"] == "0.00"
        assert body["10.2_dividends_payable"] == "0.00"

    def test_2030_not_in_line_10_parent(self):
        col = _make_column({"2030": Decimal("500")})
        body = build_balance_sheet_body(col)
        # 2030 goes to 10.2, NOT to the parent 10 (tax payable)
        assert body["10_tax_payable"] == "0.00"
        assert body["10.2_dividends_payable"] == "500.00"


class TestPartialChart:
    def test_only_asset_activity(self):
        # Only cash activity; no L or E. Result: unbalanced but well-formed.
        col = _make_column({"1000": Decimal("500")})
        body = build_balance_sheet_body(col)
        assert body["total_assets"] == "500.00"
        assert body["total_liabilities"] == "0.00"
        assert body["total_equity"] == "0.00"
        assert body["difference"] == "500.00"

    def test_only_liability_activity(self):
        col = _make_column({"2000": Decimal("500")})
        body = build_balance_sheet_body(col)
        assert body["total_assets"] == "0.00"
        assert body["total_liabilities"] == "500.00"
        assert body["difference"] == "-500.00"
