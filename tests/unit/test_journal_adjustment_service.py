"""Unit tests for the maker-checker adjustment state machine.

Exercises the service in isolation from HTTP — the invariants that
must hold even if the routes are bypassed. HTTP integration lives in
`tests/integration/test_journal_adjustments.py`.

Real `users.id` values come from `seed_user`; fabricated ints (42,
999999) fail the FK on insert. `actor_id=None` is safe (the FK is
nullable) but skips the audit trail, so use `seed_user["id"]` when a
test asserts on `approved_by_user_id`.
"""

from __future__ import annotations

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.journal_adjustments.classification import (
    JournalAdjustmentError,
)
from app.tenants.journal_adjustments.models import JournalAdjustment
from app.tenants.journal_adjustments.services import adjustment_service


def _lines_text(amount="500.00") -> str:
    """Balanced two-line adjustment: DR 1010 / CR 4000."""
    return f"1010,{amount},0\n4000,0,{amount}"


def _prepared(app, tenant, *, lines=None, ref="ADJ-1") -> int:
    """Create a draft with actor_id=None, return its id. Commits."""
    with app.app_context():
        with use_tenant(tenant):
            adj = adjustment_service.prepare(
                tenant["id"],
                reference=ref,
                description="Test adjustment",
                reason="Unit test",
                period_year=2026,
                period_month=3,
                lines=lines if lines is not None else _lines_text(),
                actor_id=None,
            )
            db.session.commit()
            return adj.id


# ---------------------------------------------------------------------------
# prepare — happy path and validation
# ---------------------------------------------------------------------------


def test_prepare_creates_draft(app, tenant):
    adj_id = _prepared(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            adj = db.session.get(JournalAdjustment, adj_id)
            assert adj.status == "draft"
            assert len(adj.lines) == 2
            assert adj.total_debit == adj.total_credit


def test_prepare_rejects_empty_lines(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.prepare(
                    tenant["id"],
                    reference="ADJ-empty",
                    description="x",
                    reason="x",
                    period_year=2026,
                    period_month=3,
                    lines="",
                    actor_id=None,
                )
            assert exc.value.code == "empty_lines"


def test_prepare_rejects_unbalanced(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.prepare(
                    tenant["id"],
                    reference="ADJ-unbal",
                    description="x",
                    reason="x",
                    period_year=2026,
                    period_month=3,
                    lines="1010,500,0\n4000,0,400",
                    actor_id=None,
                )
            assert exc.value.code == "unbalanced"


def test_prepare_rejects_duplicate_reference(app, tenant):
    _prepared(app, tenant, ref="ADJ-DUP")
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.prepare(
                    tenant["id"],
                    reference="ADJ-DUP",
                    description="x",
                    reason="x",
                    period_year=2026,
                    period_month=3,
                    lines=_lines_text(),
                    actor_id=None,
                )
            assert exc.value.code == "reference_exists"


# ---------------------------------------------------------------------------
# State machine — legitimate transitions
# ---------------------------------------------------------------------------


def test_submit_moves_to_pending(app, tenant):
    adj_id = _prepared(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()
            adj = db.session.get(JournalAdjustment, adj_id)
            assert adj.status == "pending_approval"


def test_approve_posts_and_links_entry(app, tenant, seed_user):
    adj_id = _prepared(app, tenant, ref="ADJ-appr")
    with app.app_context():
        with use_tenant(tenant):
            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()
            adjustment_service.approve(tenant["id"], adj_id, actor_id=seed_user["id"])
            db.session.commit()
            adj = db.session.get(JournalAdjustment, adj_id)
            assert adj.status == "posted"
            assert adj.journal_entry_id is not None
            assert adj.approved_by_user_id == seed_user["id"]


def test_reject_moves_to_rejected(app, tenant, seed_user):
    adj_id = _prepared(app, tenant, ref="ADJ-rej")
    with app.app_context():
        with use_tenant(tenant):
            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()
            adjustment_service.reject(
                tenant["id"],
                adj_id,
                actor_id=seed_user["id"],
                reason="Wrong account",
            )
            db.session.commit()
            adj = db.session.get(JournalAdjustment, adj_id)
            assert adj.status == "rejected"
            assert adj.rejection_reason == "Wrong account"


# ---------------------------------------------------------------------------
# State machine — illegal transitions
# ---------------------------------------------------------------------------


def test_draft_cannot_be_approved_directly(app, tenant, seed_user):
    """draft -> posted is illegal; submit must come first."""
    adj_id = _prepared(app, tenant, ref="ADJ-skip")
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.approve(tenant["id"], adj_id, actor_id=seed_user["id"])
            assert exc.value.code == "invalid_transition"


def test_pending_cannot_be_resubmitted(app, tenant):
    adj_id = _prepared(app, tenant, ref="ADJ-double")
    with app.app_context():
        with use_tenant(tenant):
            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.submit(tenant["id"], adj_id)
            assert exc.value.code == "invalid_transition"


def test_posted_cannot_be_voided_twice(app, tenant, seed_user):
    adj_id = _prepared(app, tenant, ref="ADJ-void2")
    with app.app_context():
        with use_tenant(tenant):
            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()
            adjustment_service.approve(tenant["id"], adj_id, actor_id=seed_user["id"])
            db.session.commit()
            adjustment_service.void(
                tenant["id"],
                adj_id,
                actor_id=seed_user["id"],
                reason="posted in error",
            )
            db.session.commit()
            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.void(
                    tenant["id"],
                    adj_id,
                    actor_id=seed_user["id"],
                    reason="again",
                )
            assert exc.value.code == "invalid_transition"


# ---------------------------------------------------------------------------
# Maker-checker — self-approval refused
# ---------------------------------------------------------------------------


def test_self_approval_refused(app, tenant, seed_user):
    """The preparer cannot approve their own adjustment."""
    with app.app_context():
        with use_tenant(tenant):
            adj = adjustment_service.prepare(
                tenant["id"],
                reference="ADJ-self",
                description="x",
                reason="x",
                period_year=2026,
                period_month=3,
                lines=_lines_text(),
                actor_id=seed_user["id"],
            )
            db.session.commit()
            adj_id = adj.id

            adjustment_service.submit(tenant["id"], adj_id)
            db.session.commit()

            with pytest.raises(JournalAdjustmentError) as exc:
                adjustment_service.approve(tenant["id"], adj_id, actor_id=seed_user["id"])
            assert exc.value.code == "self_approval"
