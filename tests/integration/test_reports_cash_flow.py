"""HTTP tests for /reports/cash-flow."""

from __future__ import annotations


def test_cash_flow_renders(http_client):
    resp = http_client.get("/reports/cash-flow")
    assert resp.status_code == 200
    assert b"Cash Flow Statement" in resp.data
    assert b"OPERATING ACTIVITIES" in resp.data
    assert b"INVESTING ACTIVITIES" in resp.data
    assert b"FINANCING ACTIVITIES" in resp.data
    assert b"NET CHANGE IN CASH" in resp.data
    assert b"CASH AT BEGINNING OF PERIOD" in resp.data
    assert b"CASH AT END OF PERIOD" in resp.data


def test_cash_flow_accepts_date_range(http_client):
    resp = http_client.get(
        "/reports/cash-flow",
        query_string={"start": "2025-01-01", "end": "2025-03-31"},
    )
    assert resp.status_code == 200
    assert b"01 Jan 2025" in resp.data
    assert b"31 Mar 2025" in resp.data


def test_cash_flow_csv(http_client):
    resp = http_client.get(
        "/reports/cash-flow",
        query_string={"start": "2025-09-01", "end": "2025-09-30", "format": "csv"},
    )
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert b"Section,Line,Code,Current,Comparative" in resp.data
    assert b"NET CHANGE IN CASH" in resp.data
    assert b"CASH AT END OF PERIOD" in resp.data
