"""HTTP integration tests for journal adjustments (Phase 5 Part 3).

Covers the request stack end-to-end: form → service → DB. RBAC
contract is in `test_role_smoke.py`; state machine invariants are in
`tests/unit/test_journal_adjustment_service.py`.
"""

from __future__ import annotations

from app.extensions import db
from app.tenants.accounting.models import JournalEntry
from app.tenants.journal_adjustments.models import JournalAdjustment

CSV_LINES = "1010,500.00,0\n4000,0,500.00"


# ---------------------------------------------------------------------------
# Read-only pages
# ---------------------------------------------------------------------------


def test_index_renders(app, http_client, tenant):
    resp = http_client.get("/accounting/journal-adjustments")
    assert resp.status_code == 200
    assert b"Journal adjustments" in resp.data


def test_new_form_renders(app, http_client, tenant):
    resp = http_client.get("/accounting/journal-adjustments/new")
    assert resp.status_code == 200
    assert b'name="reference"' in resp.data
    assert b'name="lines"' in resp.data


# ---------------------------------------------------------------------------
# Prepare
# ---------------------------------------------------------------------------


def test_prepare_creates_draft_and_redirects(app, http_client, tenant):
    resp = http_client.post(
        "/accounting/journal-adjustments/new",
        data={
            "reference": "ADJ-http-1",
            "description": "Test adjustment",
            "reason": "HTTP integration",
            "period_year": "2026",
            "period_month": "3",
            "lines": CSV_LINES,
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    assert "/accounting/journal-adjustments/" in resp.headers["Location"]

    with app.app_context():
        adj = db.session.query(JournalAdjustment).one()
        assert adj.status == "draft"
        assert adj.reference == "ADJ-http-1"


def test_prepare_rejects_unbalanced(app, http_client, tenant):
    resp = http_client.post(
        "/accounting/journal-adjustments/new",
        data={
            "reference": "ADJ-http-unbal",
            "description": "x",
            "reason": "x",
            "period_year": "2026",
            "period_month": "3",
            "lines": "1010,500,0\n4000,0,400",
        },
        follow_redirects=False,
    )
    # Form re-renders (200) with flash on service failure
    assert resp.status_code == 200
    assert b"unbalanced" in resp.data


# ---------------------------------------------------------------------------
# Submit → approve → posted
# ---------------------------------------------------------------------------


def _create_draft(http_client) -> int:
    resp = http_client.post(
        "/accounting/journal-adjustments/new",
        data={
            "reference": "ADJ-flow-X",
            "description": "x",
            "reason": "x",
            "period_year": "2026",
            "period_month": "3",
            "lines": CSV_LINES,
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    # Last path segment is the adjustment id
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def test_full_maker_checker_flow(app, http_client, tenant):
    """Prepare → submit → approve → posted with a linked journal entry."""
    # The http_client user (manager) prepares AND approves — the
    # service's self-approval guard means we must prep with a
    # different actor for the approve step to succeed. Approach:
    # prepare as manager, submit as manager, then set the preparer
    # id to NULL directly in DB so the approve step passes the
    # self-approval check. This is a test-only manipulation; the
    # production flow requires two real users.
    adj_id = _create_draft(http_client)

    resp = http_client.post(
        f"/accounting/journal-adjustments/{adj_id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]

    with app.app_context():
        adj = db.session.get(JournalAdjustment, adj_id)
        assert adj.status == "pending_approval"
        # Make the preparer ≠ approver for the self-approval guard
        adj.prepared_by_user_id = None
        db.session.commit()

    resp = http_client.post(
        f"/accounting/journal-adjustments/{adj_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]

    with app.app_context():
        adj = db.session.get(JournalAdjustment, adj_id)
        assert adj.status == "posted"
        assert adj.journal_entry_id is not None
        entry = db.session.get(JournalEntry, adj.journal_entry_id)
        assert entry is not None
        assert entry.source_kind == "journal.adjustment"
        assert entry.source_id == adj_id
        assert entry.total_debit == 500


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------


def test_reject_requires_reason(app, http_client, tenant):
    adj_id = _create_draft(http_client)
    http_client.post(
        f"/accounting/journal-adjustments/{adj_id}/submit",
        follow_redirects=False,
    )
    with app.app_context():
        adj = db.session.get(JournalAdjustment, adj_id)
        adj.prepared_by_user_id = None
        db.session.commit()

    resp = http_client.post(
        f"/accounting/journal-adjustments/{adj_id}/reject",
        data={"reason": ""},
        follow_redirects=True,
    )
    # Empty reason → flash error, still 200
    assert resp.status_code == 200

    with app.app_context():
        adj = db.session.get(JournalAdjustment, adj_id)
        # Status unchanged because reject was refused
        assert adj.status == "pending_approval"

    # With reason → succeeds
    resp = http_client.post(
        f"/accounting/journal-adjustments/{adj_id}/reject",
        data={"reason": "Wrong account"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        adj = db.session.get(JournalAdjustment, adj_id)
        assert adj.status == "rejected"
        assert adj.rejection_reason == "Wrong account"
