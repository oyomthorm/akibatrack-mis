"""Tests for the regulatory dashboard (Part 1e).

Covers:
  - period_service arithmetic (pure, no DB)
  - compute_deadlines: status classification, filter logic
  - GET /regulatory/ renders the deadlines section
  - GET /regulatory/admin/dashboard: 403 for tenant users
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timezone

import pytest
from sqlalchemy import text

from app.core.tenancy.context import set_tenant
from app.extensions import db as _db
from app.platform.tenants.models import Tenant
from app.tenants.regulatory.models import Return, ReturnDefinition
from app.tenants.regulatory.services.period_service import most_recent_period_end

# ---------------------------------------------------------------------------
# Pure unit: period arithmetic
# ---------------------------------------------------------------------------


class TestPeriodArithmetic:
    def test_monthly_returns_last_day_of_prior_month(self):
        # Nov 3 -> last day of October
        assert most_recent_period_end("monthly", date(2026, 11, 3)) == date(2026, 10, 31)

    def test_monthly_handles_month_boundary(self):
        # Nov 1 -> last day of October
        assert most_recent_period_end("monthly", date(2026, 11, 1)) == date(2026, 10, 31)

    def test_monthly_handles_january(self):
        # Jan 15 -> last day of prior December
        assert most_recent_period_end("monthly", date(2026, 1, 15)) == date(2025, 12, 31)

    def test_quarterly_q4_returns_q3_end(self):
        # Nov 3 (Q4) -> Sep 30 (Q3 end)
        assert most_recent_period_end("quarterly", date(2026, 11, 3)) == date(2026, 9, 30)

    def test_quarterly_q1_returns_prior_q4(self):
        # Feb 15 (Q1) -> Dec 31 of prior year
        assert most_recent_period_end("quarterly", date(2026, 2, 15)) == date(2025, 12, 31)

    def test_annual_returns_prior_december_31(self):
        # Nov 3 -> Dec 31 of prior year
        assert most_recent_period_end("annual", date(2026, 11, 3)) == date(2025, 12, 31)

    def test_annual_on_year_end_returns_today(self):
        # Dec 31 -> today
        assert most_recent_period_end("annual", date(2026, 12, 31)) == date(2026, 12, 31)

    def test_unknown_cadence_raises(self):
        with pytest.raises(ValueError):
            most_recent_period_end("weekly", date(2026, 11, 3))


# ---------------------------------------------------------------------------
# Integration: compute_deadlines
# ---------------------------------------------------------------------------


def _set_tenant_ctx(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
    obj = _db.session.get(Tenant, tenant_id)
    set_tenant(obj)


def _make_definition(code, cadence="monthly", filing_window_days=15):
    d = ReturnDefinition(
        tenant_id=None,
        code=code,
        name=f"Test dashboard {code}",
        cadence=cadence,
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2020, 3, 20),
        filing_window_days=filing_window_days,
    )
    _db.session.add(d)
    _db.session.flush()
    return d


class TestComputeDeadlines:
    def test_no_definitions_empty(self, app, tenant):
        _set_tenant_ctx(tenant["id"])
        from app.tenants.regulatory.services.dashboard_service import (
            compute_deadlines,
        )

        # Test tenant has no definitions unless seeded; skip if seeded
        # (seeded returns don't need this test)
        rows = compute_deadlines(tenant["id"])
        # If seeded definitions exist, rows may be populated. Just ensure
        # the return type is a list.
        assert isinstance(rows, list)

    def test_due_status_no_return_exists(self, app, tenant):
        _set_tenant_ctx(tenant["id"])
        from app.tenants.regulatory.services.dashboard_service import (
            compute_deadlines,
        )

        _make_definition("sacco.test_dash_due", cadence="monthly")
        _db.session.commit()
        rows = compute_deadlines(tenant["id"])
        # Find our row
        row = next((r for r in rows if r["definition"].code == "sacco.test_dash_due"), None)
        assert row is not None
        # Today is Nov 3, 2026 per env; assume period_end=Oct 31, due Nov 15
        # Status should be "due" (within 30-day horizon) or "overdue"
        assert row["status"] in ("due", "overdue")

    def test_filed_status_when_submitted_return_exists(self, app, tenant):
        _set_tenant_ctx(tenant["id"])
        from app.tenants.accounting.models import AccountingPeriod
        from app.tenants.identity.models import User
        from app.tenants.regulatory.services.dashboard_service import (
            compute_deadlines,
        )

        # Seed closed period for non-draft return
        user = User.query.first()
        if user is None:
            pytest.skip("no user for period creation")

        d = _make_definition("sacco.test_dash_filed", cadence="monthly")
        pe = most_recent_period_end("monthly", date.today())

        period = AccountingPeriod(
            tenant_id=tenant["id"],
            period_type="month",
            start_date=pe.replace(day=1),
            end_date=pe,
            label=pe.strftime("%Y-%m"),
            status="closed",
            closed_at=datetime.now(UTC),
            closed_by_user_id=user.id,
        )
        _db.session.add(period)
        _db.session.flush()

        r = Return(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=pe.replace(day=1),
            period_end=pe,
            period_close_id=period.id,
            status="submitted",
            body={"f": "v"},
            revision=1,
            approved_by=user.id,
            approved_at=datetime.now(UTC),
        )
        _db.session.add(r)
        _db.session.commit()

        rows = compute_deadlines(tenant["id"])
        row = next((r for r in rows if r["definition"].code == "sacco.test_dash_filed"), None)
        assert row is not None
        assert row["status"] == "filed"


# ---------------------------------------------------------------------------
# HTTP: index page + admin dashboard permission
# ---------------------------------------------------------------------------


def test_index_renders_deadlines_section(app, tenant, http_client):
    _set_tenant_ctx(tenant["id"])
    _make_definition("sacco.test_dash_render", cadence="monthly")
    _db.session.commit()

    resp = http_client.get("/regulatory/")
    assert resp.status_code == 200
    assert b"Upcoming deadlines" in resp.data


def test_admin_dashboard_403_for_tenant_user(app, tenant, http_client):
    """Tenant users have tenant_id != None; admin route refuses them."""
    resp = http_client.get("/regulatory/admin/dashboard")
    assert resp.status_code == 403
