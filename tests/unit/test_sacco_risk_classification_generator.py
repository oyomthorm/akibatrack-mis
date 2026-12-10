"""Unit tests for the sacco.risk_classification generator (Form 1).

Pure tests: _umra_classify, _dpd_for_loan, and build_risk_classification_body
are exercised directly. No DB. Integration tests live in
tests/integration/test_sacco_risk_classification_pipeline.py.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_risk_classification import (
    UMRA_PROVISION_PCT,
    _dpd_for_loan,
    _umra_classify,
    build_risk_classification_body,
)


class _FakeLoan:
    def __init__(self, status, days_past_due, schedule=None):
        self.status = status
        self.days_past_due = days_past_due
        self.schedule = schedule if schedule is not None else []


# --------------------------------------------------------------- classification


class TestClassificationBoundaries:
    def test_zero_is_performing(self):
        assert _umra_classify(0) == "performing"

    def test_negative_is_performing(self):
        # Defensive: a negative dpd is not possible from compute_dpd,
        # but treat it as current rather than raising.
        assert _umra_classify(-5) == "performing"

    def test_one_is_watch(self):
        assert _umra_classify(1) == "watch"

    def test_sixty_is_watch(self):
        assert _umra_classify(60) == "watch"

    def test_sixty_one_is_substandard(self):
        assert _umra_classify(61) == "substandard"

    def test_ninety_is_substandard(self):
        assert _umra_classify(90) == "substandard"

    def test_ninety_one_is_doubtful(self):
        assert _umra_classify(91) == "doubtful"

    def test_one_eighty_is_doubtful(self):
        assert _umra_classify(180) == "doubtful"

    def test_one_eighty_one_is_loss(self):
        assert _umra_classify(181) == "loss"


# --------------------------------------------------------------- frozen dpd


class TestDpdForLoan:
    def test_active_loan_uses_computed_dpd(self):
        # Empty schedule -> compute_dpd returns 0 regardless of the
        # cached days_past_due field.
        loan = _FakeLoan(status="active", days_past_due=999)
        assert _dpd_for_loan(loan, date.today()) == 0

    def test_suspended_loan_uses_frozen_dpd(self):
        # Suspended loan's days_past_due is authoritative per ADR-0036
        # D10 (compute_dpd would return 0 on empty schedule, but frozen
        # is 45).
        loan = _FakeLoan(status="suspended", days_past_due=45)
        assert _dpd_for_loan(loan, date.today()) == 45


# --------------------------------------------------------------- empty body


class TestBuildBodyEmpty:
    def test_empty_rows_produces_zero_body(self):
        body = build_risk_classification_body([])
        for label in ("performing", "watch", "substandard", "doubtful", "loss"):
            entry = body["unrescheduled"][label]
            assert entry["count"] == 0
            assert entry["outstanding"] == "0.00"
            assert entry["provision_amount"] == "0.00"
        assert body["unrescheduled"]["subtotal"]["count"] == 0
        assert body["grand_total"]["count"] == 0
        assert body["grand_total"]["outstanding"] == "0.00"

    def test_rescheduled_block_all_zero(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 0)])
        for label in ("performing", "watch", "substandard", "doubtful", "loss"):
            assert body["rescheduled"][label]["count"] == 0
            assert body["rescheduled"][label]["outstanding"] == "0.00"
        assert body["rescheduled"]["subtotal"]["count"] == 0


# --------------------------------------------------------------- single-loan


class TestBuildBodySingleLoan:
    def test_performing_loan_1pct(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 0)])
        entry = body["unrescheduled"]["performing"]
        assert entry["count"] == 1
        assert entry["outstanding"] == "1000.00"
        assert entry["provision_pct"] == "1.00"
        assert entry["provision_amount"] == "10.00"

    def test_watch_loan_5pct(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 30)])
        entry = body["unrescheduled"]["watch"]
        assert entry["count"] == 1
        assert entry["provision_pct"] == "5.00"
        assert entry["provision_amount"] == "50.00"

    def test_substandard_loan_25pct(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 75)])
        entry = body["unrescheduled"]["substandard"]
        assert entry["provision_pct"] == "25.00"
        assert entry["provision_amount"] == "250.00"

    def test_doubtful_loan_50pct(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 120)])
        entry = body["unrescheduled"]["doubtful"]
        assert entry["provision_pct"] == "50.00"
        assert entry["provision_amount"] == "500.00"

    def test_loss_loan_100pct(self):
        body = build_risk_classification_body([(Decimal("1000.00"), 200)])
        entry = body["unrescheduled"]["loss"]
        assert entry["provision_pct"] == "100.00"
        assert entry["provision_amount"] == "1000.00"


# --------------------------------------------------------------- multi-loan


class TestBuildBodyMultipleLoans:
    def test_same_bucket_aggregates(self):
        body = build_risk_classification_body(
            [
                (Decimal("1000.00"), 0),
                (Decimal("500.00"), 0),
            ]
        )
        entry = body["unrescheduled"]["performing"]
        assert entry["count"] == 2
        assert entry["outstanding"] == "1500.00"
        assert entry["provision_amount"] == "15.00"  # 1% of 1500

    def test_different_buckets_separate(self):
        body = build_risk_classification_body(
            [
                (Decimal("1000.00"), 0),  # performing
                (Decimal("500.00"), 30),  # watch
                (Decimal("400.00"), 120),  # doubtful
            ]
        )
        assert body["unrescheduled"]["performing"]["count"] == 1
        assert body["unrescheduled"]["watch"]["count"] == 1
        assert body["unrescheduled"]["doubtful"]["count"] == 1
        # Grand total: count=3, outstanding=1900, provision=10+25+200=235
        assert body["grand_total"]["count"] == 3
        assert body["grand_total"]["outstanding"] == "1900.00"
        assert body["grand_total"]["provision_amount"] == "235.00"


# --------------------------------------------------------------- rounding


class TestProvisionRounding:
    def test_round_half_up(self):
        # 66.67 * 25% = 16.6675, rounds half-up to 16.67
        body = build_risk_classification_body([(Decimal("66.67"), 75)])
        entry = body["unrescheduled"]["substandard"]
        assert entry["provision_amount"] == "16.67"

    def test_performing_1pct_of_small_amount(self):
        # 10.01 * 1% = 0.1001, rounds to 0.10
        body = build_risk_classification_body([(Decimal("10.01"), 0)])
        entry = body["unrescheduled"]["performing"]
        assert entry["provision_amount"] == "0.10"


# --------------------------------------------------------------- zero principal


class TestZeroPrincipalSkipped:
    def test_zero_principal_loan_not_counted(self):
        body = build_risk_classification_body(
            [
                (Decimal("0.00"), 0),
                (Decimal("100.00"), 0),
            ]
        )
        assert body["unrescheduled"]["performing"]["count"] == 1
        assert body["unrescheduled"]["performing"]["outstanding"] == "100.00"
