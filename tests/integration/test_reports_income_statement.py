"""HTTP tests for /reports/income-statement."""

from __future__ import annotations


def test_income_statement_renders(http_client):
    resp = http_client.get("/reports/income-statement")
    assert resp.status_code == 200
    assert b"Income Statement" in resp.data
    assert b"MEMBER FINANCE INCOME" in resp.data
    assert b"OTHER INCOME" in resp.data
    assert b"OPERATING EXPENSES" in resp.data
    assert b"NET INCOME" in resp.data


def test_income_statement_accepts_date_range(http_client):
    resp = http_client.get(
        "/reports/income-statement",
        query_string={"start": "2025-01-01", "end": "2025-03-31"},
    )
    assert resp.status_code == 200
    # The header row should show the requested dates
    assert b"01 Jan 2025" in resp.data
    assert b"31 Mar 2025" in resp.data


def test_income_statement_rejects_reversed_range(http_client):
    """End before start shows a validation error, not a 500."""
    resp = http_client.get(
        "/reports/income-statement",
        query_string={"start": "2025-03-31", "end": "2025-01-01"},
    )
    assert resp.status_code == 200  # form validation error, not crash
    assert b"End date must be on or after start date" in resp.data


def test_income_statement_csv(http_client):
    resp = http_client.get(
        "/reports/income-statement",
        query_string={"start": "2025-09-01", "end": "2025-09-30", "format": "csv"},
    )
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert b"Section,Line,Code,Current,Comparative" in resp.data
    assert b"MEMBER FINANCE INCOME,Interest Income" in resp.data
    assert b"NET INCOME" in resp.data
