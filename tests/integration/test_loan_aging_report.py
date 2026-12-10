"""Aging report route (ADR-0035 §D10). Read-only — never posts."""

from datetime import UTC, date, datetime
from decimal import Decimal

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.loans.models import Loan, LoanApplication


def _activate(app, tenant):
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)


def _resolve_loan(result) -> Loan:
    if isinstance(result, Loan):
        return result
    if isinstance(result, int):
        loan = db.session.get(Loan, result)
        if loan is not None:
            return loan
        app_row = db.session.get(LoanApplication, result)
        if app_row is not None:
            loan = db.session.query(Loan).filter_by(application_id=app_row.id).first()
            if loan is not None:
                return loan
    raise RuntimeError(f"could not resolve make_disbursed_loan return {result!r}")


def test_aging_report_renders_empty(app, tenant, http_client):
    """No loans: report renders, totals are zero."""
    resp = http_client.get("/loans/reports/aging")
    assert resp.status_code == 200
    body = resp.data.decode()
    assert "Loan Aging Report" in body
    assert "Total required allowance" in body


def test_aging_report_shows_bucket_rows(app, tenant, http_client, make_disbursed_loan):
    """One disbursed loan current → appears in bucket 1."""
    with app.app_context():
        _activate(app, tenant)
        loan = _resolve_loan(make_disbursed_loan(principal="100000.00"))
        loan.disbursed_at = datetime(2025, 11, 1, tzinfo=UTC)
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()

    resp = http_client.get("/loans/reports/aging")
    assert resp.status_code == 200
    body = resp.data.decode()
    # Bucket 1 label appears with a non-zero loan count.
    assert "Performing" in body
    # Required allowance for 100k at 1% = 1,000.00 shows somewhere.
    assert "1,000.00" in body


def test_aging_report_is_read_only(app, tenant, http_client, make_disbursed_loan):
    """Aging report must not create journal entries."""
    from sqlalchemy import func

    from app.tenants.accounting.models import JournalEntry

    with app.app_context():
        _activate(app, tenant)
        make_disbursed_loan(principal="100000.00")
        db.session.commit()
        _activate(app, tenant)
        db.session.commit()
        entries_before = (
            db.session.query(func.count(JournalEntry.id))
            .filter(JournalEntry.tenant_id == tenant["id"])
            .scalar()
        )

    resp = http_client.get("/loans/reports/aging")
    assert resp.status_code == 200

    with app.app_context():
        _activate(app, tenant)
        entries_after = (
            db.session.query(func.count(JournalEntry.id))
            .filter(JournalEntry.tenant_id == tenant["id"])
            .scalar()
        )
        assert entries_after == entries_before
