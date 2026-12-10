"""Unit tests for PeriodCloseService (ADR-0044, Phase 5 Part 4).

The exit criterion (ADR-0044 §D13):
  - close transfers (year close posts closing entry; month close does not)
  - reopen reverses (year reopen reverses the closing entry)
  - lock blocks (is_locked() returns True inside a closed period)

Exercises the service in isolation from HTTP. HTTP integration lives
in `tests/integration/test_period_close.py`.

Real `users.id` values come from `seed_user`. The service tolerates
`user=None` (audit fields go NULL) but tests pass a real user where
the audit trail matters.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.models import (
    AccountingPeriod,
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.accounting.services.period_close_service import (
    PeriodCloseService,
    PeriodError,
    _add_year_minus_day,
    _fiscal_year_bounds,
    _fiscal_year_label,
    _last_day_of_month,
)


def _user(seed_user):
    return type("U", (), {"id": seed_user["id"]})()


def _post_income(app, tenant, amount="100.00"):
    """DR 1010 / CR 4000 — a slice of income activity."""
    with app.app_context():
        with use_tenant(tenant):
            GLService.post(
                source_kind="test.income",
                source_id=None,
                posting_date=date(2026, 3, 15),
                lines=[
                    {"code": "1010", "debit": amount, "credit": "0"},
                    {"code": "4000", "debit": "0", "credit": amount},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()


def _post_expense(app, tenant, amount="30.00"):
    """DR 5000 / CR 1010 — a slice of expense activity."""
    with app.app_context():
        with use_tenant(tenant):
            GLService.post(
                source_kind="test.expense",
                source_id=None,
                posting_date=date(2026, 3, 16),
                lines=[
                    {"code": "5000", "debit": amount, "credit": "0"},
                    {"code": "1010", "debit": "0", "credit": amount},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_last_day_of_month():
    assert _last_day_of_month(date(2026, 1, 15)) == date(2026, 1, 31)
    assert _last_day_of_month(date(2026, 2, 1)) == date(2026, 2, 28)
    assert _last_day_of_month(date(2024, 2, 10)) == date(2024, 2, 29)


def test_add_year_minus_day_calendar():
    assert _add_year_minus_day(date(2026, 1, 1)) == date(2026, 12, 31)


def test_add_year_minus_day_july():
    assert _add_year_minus_day(date(2026, 7, 1)) == date(2027, 6, 30)


def test_add_year_minus_day_leap():
    assert _add_year_minus_day(date(2024, 2, 29)) == date(2025, 2, 28)


def test_fiscal_year_label_calendar():
    assert _fiscal_year_label(date(2026, 1, 1), date(2026, 12, 31)) == "FY2026"


def test_fiscal_year_label_july():
    assert _fiscal_year_label(date(2026, 7, 1), date(2027, 6, 30)) == "FY2026-27"


def test_fiscal_year_bounds_calendar(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            start, end = _fiscal_year_bounds(tenant["id"], date(2026, 6, 15))
            assert start == date(2026, 1, 1)
            assert end == date(2026, 12, 31)


# ---------------------------------------------------------------------------
# close_month — exit criterion: month close does not post an entry
# ---------------------------------------------------------------------------


def test_close_month_creates_row_no_entry(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_month(
                tenant_id=tenant["id"],
                year=2026,
                month=3,
                user=user,
            )
            db.session.commit()
            assert period.period_type == "month"
            assert period.status == "closed"
            assert period.closing_entry_id is None
            assert period.label == "Mar 2026"
            assert period.closed_at is not None


def test_close_month_already_closed_refused(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            PeriodCloseService.close_month(
                tenant_id=tenant["id"],
                year=2026,
                month=3,
                user=user,
            )
            db.session.commit()
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(PeriodError) as exc:
                PeriodCloseService.close_month(
                    tenant_id=tenant["id"],
                    year=2026,
                    month=3,
                    user=user,
                )
            assert exc.value.code == "already_closed"


# ---------------------------------------------------------------------------
# close_year — exit criterion: year close posts the closing entry
# ---------------------------------------------------------------------------


def test_close_year_posts_closing_entry(app, tenant, seed_user):
    _post_income(app, tenant, "100.00")
    _post_expense(app, tenant, "30.00")
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_year(
                tenant_id=tenant["id"],
                fiscal_year_start=date(2026, 1, 1),
                user=user,
            )
            db.session.commit()
            assert period.period_type == "year"
            assert period.status == "closed"
            assert period.label == "FY2026"
            assert period.closing_entry_id is not None

            entry = db.session.get(JournalEntry, period.closing_entry_id)
            assert entry.source_kind == "period.close"
            assert entry.posting_date == date(2026, 12, 31)

            expectations = {
                "4000": (Decimal("100"), Decimal("0")),
                "5000": (Decimal("0"), Decimal("30")),
                "3000": (Decimal("0"), Decimal("70")),
            }
            for code, (exp_dr, exp_cr) in expectations.items():
                acct = GLAccount.query.filter_by(
                    tenant_id=tenant["id"],
                    code=code,
                ).first()
                line = JournalLine.query.filter_by(
                    entry_id=entry.id,
                    account_id=acct.id,
                ).first()
                assert line is not None, f"missing line for {code}"
                assert Decimal(line.debit) == exp_dr
                assert Decimal(line.credit) == exp_cr


def test_close_year_no_activity_no_entry(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_year(
                tenant_id=tenant["id"],
                fiscal_year_start=date(2025, 1, 1),
                user=user,
            )
            db.session.commit()
            assert period.closing_entry_id is None
            assert period.status == "closed"


# ---------------------------------------------------------------------------
# reopen — exit criterion: year reopen reverses the closing entry
# ---------------------------------------------------------------------------


def test_reopen_year_reverses_closing_entry(app, tenant, seed_user):
    _post_income(app, tenant, "100.00")
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_year(
                tenant_id=tenant["id"],
                fiscal_year_start=date(2026, 1, 1),
                user=user,
            )
            db.session.commit()
            pid = period.id
            entry_id = period.closing_entry_id
            assert entry_id is not None

    with app.app_context():
        with use_tenant(tenant):
            p = db.session.get(AccountingPeriod, pid)
            PeriodCloseService.reopen(
                period=p,
                user=user,
                reason="Testing reopen reverses the closing entry",
            )
            db.session.commit()
            assert p.status == "open"
            assert p.closing_entry_id is None
            assert p.reopened_at is not None
            original = db.session.get(JournalEntry, entry_id)
            assert original.reversed_by_entry_id is not None


def test_reopen_month_has_no_entry_to_reverse(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_month(
                tenant_id=tenant["id"],
                year=2026,
                month=4,
                user=user,
            )
            db.session.commit()
            pid = period.id
    with app.app_context():
        with use_tenant(tenant):
            p = db.session.get(AccountingPeriod, pid)
            PeriodCloseService.reopen(
                period=p,
                user=user,
                reason="Reopening month for a correction pass",
            )
            db.session.commit()
            assert p.status == "open"


def test_reopen_reason_too_short_refused(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService.close_month(
                tenant_id=tenant["id"],
                year=2026,
                month=5,
                user=user,
            )
            db.session.commit()
            pid = period.id
    with app.app_context():
        with use_tenant(tenant):
            p = db.session.get(AccountingPeriod, pid)
            with pytest.raises(PeriodError) as exc:
                PeriodCloseService.reopen(period=p, user=user, reason="oops")
            assert exc.value.code == "reason_too_short"


def test_reopen_already_open_refused(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            period = PeriodCloseService._get_or_create(
                tenant["id"],
                "month",
                date(2026, 6, 1),
                date(2026, 6, 30),
                label="Jun 2026",
            )
            db.session.commit()
            with pytest.raises(PeriodError) as exc:
                PeriodCloseService.reopen(
                    period=period,
                    user=user,
                    reason="Should not be allowed for an open period",
                )
            assert exc.value.code == "not_closed"


# ---------------------------------------------------------------------------
# is_locked — exit criterion: lock blocks
# ---------------------------------------------------------------------------


def test_is_locked_after_close_month(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            PeriodCloseService.close_month(
                tenant_id=tenant["id"],
                year=2026,
                month=7,
                user=user,
            )
            db.session.commit()
    with app.app_context():
        with use_tenant(tenant):
            assert PeriodCloseService.is_locked(tenant["id"], date(2026, 7, 15))
            assert not PeriodCloseService.is_locked(tenant["id"], date(2026, 8, 1))


def test_is_locked_after_close_year(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            PeriodCloseService.close_year(
                tenant_id=tenant["id"],
                fiscal_year_start=date(2025, 1, 1),
                user=user,
            )
            db.session.commit()
    with app.app_context():
        with use_tenant(tenant):
            assert PeriodCloseService.is_locked(tenant["id"], date(2025, 6, 15))
            assert not PeriodCloseService.is_locked(tenant["id"], date(2026, 1, 1))
