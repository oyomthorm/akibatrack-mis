"""Unit tests for KpiService (Phase 5.5)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.dashboard.services.kpi_service import KpiService


def test_kpi_service_zero_state(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            kpis = KpiService.compute()
            assert kpis["total_savings"] == Decimal("0.00")
            assert kpis["loans_outstanding"] == Decimal("0.00")
            assert kpis["cash_on_hand"] == Decimal("0.00")
            assert kpis["member_count"] == 0


def test_kpi_service_cash_on_hand(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            GLService.post(
                source_kind="test.kpi.cash",
                source_id=None,
                posting_date=date(2026, 4, 1),
                lines=[
                    {"code": "1000", "debit": Decimal("500.00"), "credit": Decimal("0.00")},
                    {"code": "4000", "debit": Decimal("0.00"), "credit": Decimal("500.00")},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()

            kpis = KpiService.compute()
            assert kpis["cash_on_hand"] == Decimal("500.00")
            # Cash movement doesn't touch savings/loans/members
            assert kpis["total_savings"] == Decimal("0.00")
            assert kpis["loans_outstanding"] == Decimal("0.00")
            assert kpis["member_count"] == 0
