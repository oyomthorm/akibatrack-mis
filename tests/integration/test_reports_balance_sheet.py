"""HTTP tests for /reports/balance-sheet."""

from __future__ import annotations


def test_balance_sheet_renders(http_client):
    resp = http_client.get("/reports/balance-sheet")
    assert resp.status_code == 200
    assert b"Balance Sheet" in resp.data
    assert b"ASSETS" in resp.data
    assert b"LIABILITIES" in resp.data
    assert b"EQUITY" in resp.data
    assert b"TOTAL ASSETS" in resp.data
    assert b"TOTAL LIABILITIES AND EQUITY" in resp.data


def test_balance_sheet_accepts_as_of(http_client):
    resp = http_client.get(
        "/reports/balance-sheet",
        query_string={"as_of": "2025-09-30"},
    )
    assert resp.status_code == 200
    assert b"30 Sep 2025" in resp.data


def test_balance_sheet_csv(http_client):
    resp = http_client.get(
        "/reports/balance-sheet",
        query_string={"as_of": "2026-10-19", "format": "csv"},
    )
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert b"Section,Line,Code,Current,Comparative" in resp.data
    assert b"TOTAL ASSETS" in resp.data
    assert b"TOTAL LIABILITIES AND EQUITY" in resp.data
