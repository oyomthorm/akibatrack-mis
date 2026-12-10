"""Integration tests for sacco.risk_classification end-to-end.

Verifies:
  - the generator is registered on import of the returns package
  - empty tenant produces all-zero body
  - a real disbursed loan (from make_disbursed_loan) classifies as
    performing with the correct 1% provision

The classification matrix for every bucket is covered by unit tests;
integration exercises the query path against real Loan rows.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.regulatory.returns import get_generator


def _set_tenant(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


class TestRegistration:
    def test_generator_is_registered(self):
        gen = get_generator("sacco.risk_classification")
        assert gen is not None
        from app.tenants.regulatory.returns.sacco_risk_classification import (
            SaccoRiskClassificationGenerator,
        )

        assert isinstance(gen, SaccoRiskClassificationGenerator)


class TestEndToEnd:
    def test_empty_tenant_produces_zero_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        body = get_generator("sacco.risk_classification").generate(
            tenant,
            date(2026, 9, 1),
            date(2026, 9, 30),
        )
        assert body["unrescheduled"]["performing"]["count"] == 0
        assert body["unrescheduled"]["performing"]["outstanding"] == "0.00"
        assert body["grand_total"]["count"] == 0

    def test_real_disbursed_loan_classifies_as_performing(
        self,
        db_session,
        tenant,
        make_disbursed_loan,
    ):
        # make_disbursed_loan's internal LoanProduct has
        # min_amount=10000.00; anything below the minimum fails form
        # validation (200 re-render, not 302). 50000.00 is mid-range
        # and gives a clean 500.00 provision at 1%.
        _set_tenant(tenant["id"])
        make_disbursed_loan(principal="50000.00", term_months=6)

        body = get_generator("sacco.risk_classification").generate(
            tenant,
            date.today(),
            date.today(),
        )

        # Fresh loan: DPD 0, so it lands in performing.
        entry = body["unrescheduled"]["performing"]
        assert entry["count"] == 1
        assert Decimal(entry["outstanding"]) == Decimal("50000.00")
        assert entry["provision_pct"] == "1.00"
        assert entry["provision_amount"] == "500.00"

        # No loan in any other bucket.
        for label in ("watch", "substandard", "doubtful", "loss"):
            assert body["unrescheduled"][label]["count"] == 0

        assert body["grand_total"]["count"] == 1
        assert Decimal(body["grand_total"]["outstanding"]) == Decimal("50000.00")
