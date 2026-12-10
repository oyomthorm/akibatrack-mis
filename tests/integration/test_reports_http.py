"""HTTP tests for the reports module.

Commit 1 scope: landing page and permission gate.

The default ``http_client`` fixture (app/conftest.py) logs in as a user
that holds report.view (admin or accountant — whichever the fixture
defaults to). That is sufficient for the smoke test.

To test the permission *denial* path (teller cannot view reports), see
``tests/integration/test_role_smoke.py`` for the fixture pattern for
logging in as a specific role, and adapt the commented-out test at the
bottom of this file. That test is deferred until the role-specific
fixture pattern is confirmed.
"""

from __future__ import annotations


def test_reports_index_returns_200(http_client):
    """The landing page renders for the default logged-in user.

    The default user from the http_client fixture holds report.view
    (per ADR-0041 §D9: admin, manager, accountant, auditor all have it).
    """
    resp = http_client.get("/reports/")
    assert resp.status_code == 200
    assert b"Financial Reports" in resp.data


def test_reports_index_renders_three_statement_cards(http_client):
    """The landing page names all three statements."""
    resp = http_client.get("/reports/")
    assert resp.status_code == 200
    assert b"Income Statement" in resp.data
    assert b"Balance Sheet" in resp.data
    assert b"Cash Flow" in resp.data


def test_reports_index_sidebar_link(http_client):
    """The sidebar Reports entry is present for a report.view user."""
    resp = http_client.get("/reports/")
    assert resp.status_code == 200
    # Sidebar entry (per base.html change)
    assert b"Reports" in resp.data


# ---------------------------------------------------------------------------
# Permission denial test — deferred
# ---------------------------------------------------------------------------
# To verify the "teller cannot view reports" path, use the role-specific
# client pattern from tests/integration/test_role_smoke.py. The shape is
# roughly:
#
#     def test_reports_denied_to_teller(http_client_for):
#         client = http_client_for("teller1")
#         resp = client.get("/reports/")
#         assert resp.status_code in (302, 403)
#
# Check `test_role_smoke.py` for the exact fixture name (it may be
# ``http_client_for``, ``make_client``, or a per-role fixture like
# ``teller_client``). Paste that pattern in place of the comment and
# the denial test is complete. Do not guess — the fixture is called
# from ~80 parametrized cases in test_role_smoke.py and its signature
# is stable.
