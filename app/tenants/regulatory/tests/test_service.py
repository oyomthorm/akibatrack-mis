"""ReturnService tests for regulatory returns (Phase 9 Part 1a).

Exercises every classmethod: happy path plus each refusal mode, in the
same check order the implementation uses. Cross-cutting transitions
and freeze predicates are covered in test_transitions.py; this file
tests the service layer only.

User/permission setup: _ensure_users creates platform-scoped users
(tenant_id IS NULL) with the 'manager' role, which carries
regulatory.approve (commit 8545e3f). Platform users are permitted by
RLS via NULLABLE_TENANT_TABLES.
"""

from datetime import UTC, date, datetime

import pytest

from app.extensions import db as _db
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.regulatory.approval import ApprovalError
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnSubmission,
)
from app.tenants.regulatory.service import RegulatoryError, ReturnService
from app.tenants.regulatory.transitions import InvalidTransition

_T = datetime(2026, 10, 31, 12, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_tenant(tenant_id):
    _db.session.execute(text_set_tenant(tenant_id))


def text_set_tenant(tenant_id):
    from sqlalchemy import text

    return text(f"SET LOCAL app.current_tenant = {int(tenant_id)}")


def _make_definition(tenant_id, *, active=True, code="TEST_RET"):
    d = ReturnDefinition(
        tenant_id=tenant_id,
        code=code,
        name=f"Test Return {code}",
        cadence="monthly",
        applies_to="sacco",
        active=active,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_closed_period(tenant_id, *, start=None, end=None, label="Oct 2026"):
    p = AccountingPeriod(
        tenant_id=tenant_id,
        period_type="month",
        start_date=start or date(2026, 10, 1),
        end_date=end or date(2026, 10, 31),
        label=label,
        status="closed",
        closed_at=_T,
    )
    _db.session.add(p)
    _db.session.flush()
    return p


def _make_open_period(tenant_id, *, start=None, end=None, label="Sep 2026"):
    p = AccountingPeriod(
        tenant_id=tenant_id,
        period_type="month",
        start_date=start or date(2026, 9, 1),
        end_date=end or date(2026, 9, 30),
        label=label,
        status="open",
    )
    _db.session.add(p)
    _db.session.flush()
    return p


def _make_draft(tenant_id, definition_id, *, start=None, end=None, body=None, period_close_id=None):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition_id,
        period_start=start or date(2026, 10, 1),
        period_end=end or date(2026, 10, 31),
        status="draft",
        body=body if body is not None else {"x": 1},
        revision=1,
        is_stale=False,
        period_close_id=period_close_id,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _ensure_users(db_session, count=2):
    """Ensure `count` distinct users exist with the manager role.

    Manager role carries regulatory.approve (8545e3f). Platform-scoped
    (tenant_id IS NULL) so RLS permits via NULLABLE_TENANT_TABLES.
    """
    from app.tenants.identity.models import Role, User

    users = User.query.filter(User.deleted_at.is_(None)).limit(count).all()
    if len(users) >= count:
        return users[:count]
    role = Role.query.filter_by(name="manager", tenant_id=None).first()
    if role is None:
        pytest.skip("no system 'manager' role seeded")
    existing = User.query.count()
    while len(users) < count:
        n = existing + len(users) + 1
        u = User(
            tenant_id=None,
            username=f"reg_svc_{n}",
            email=f"reg_svc_{n}@test.local",
            role_id=role.id,
            active=True,
        )
        u.set_password("reg-svc-password-1")
        db_session.add(u)
        db_session.flush()
        users.append(u)
    return users[:count]


def _make_submission(
    tenant_id, return_id, *, users, rejection_reason=None, acknowledgement_ref=None
):
    sub = ReturnSubmission(
        tenant_id=tenant_id,
        return_id=return_id,
        submitted_at=_T,
        submitted_by=users[0].id,
        approved_by=users[1].id,
        revision_at_submission=1,
    )
    if rejection_reason is not None:
        sub.rejection_reason = rejection_reason
        sub.rejected_at = _T
    if acknowledgement_ref is not None:
        sub.acknowledgement_ref = acknowledgement_ref
        sub.acknowledged_at = _T
    _db.session.add(sub)
    _db.session.flush()
    return sub


# ---------------------------------------------------------------------------
# create_draft
# ---------------------------------------------------------------------------


class TestCreateDraft:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            body={"k": 1},
        )
        assert r.id is not None
        assert r.status == "draft"
        assert r.revision == 1
        assert r.is_stale is False
        assert r.body == {"k": 1}

    def test_default_body_is_dict(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
        )
        assert r.body == {}

    def test_date_order(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.create_draft(
                tenant_id=tenant["id"],
                definition_id=d.id,
                period_start=date(2026, 10, 31),
                period_end=date(2026, 10, 1),
            )
        assert exc.value.code == "date_order"

    def test_definition_not_found(self, db_session, tenant):
        _set_tenant(tenant["id"])
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.create_draft(
                tenant_id=tenant["id"],
                definition_id=999999,
                period_start=date(2026, 10, 1),
                period_end=date(2026, 10, 31),
            )
        assert exc.value.code == "definition_not_found"

    def test_definition_inactive(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], active=False)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.create_draft(
                tenant_id=tenant["id"],
                definition_id=d.id,
                period_start=date(2026, 10, 1),
                period_end=date(2026, 10, 31),
            )
        assert exc.value.code == "definition_inactive"

    def test_current_revision_exists(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
        )
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.create_draft(
                tenant_id=tenant["id"],
                definition_id=d.id,
                period_start=date(2026, 10, 1),
                period_end=date(2026, 10, 31),
            )
        assert exc.value.code == "current_revision_exists"


# ---------------------------------------------------------------------------
# regenerate
# ---------------------------------------------------------------------------


class TestRegenerate:
    def test_draft_mutates_in_place(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id, body={"old": 1})
        original_id = r.id
        out = ReturnService.regenerate(r, body={"new": 2})
        assert out.id == original_id
        assert out.body == {"new": 2}
        assert out.status == "draft"
        assert out.revision == 1

    def test_draft_frozen_raises(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.regenerate(r, body={"new": 2})
        assert exc.value.code == "frozen"

    def test_non_draft_supersedes(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "ready_for_review"
        _db.session.flush()
        original_id = r.id
        new_r = ReturnService.regenerate(r, body={"rev": 2})
        assert new_r.id != original_id
        assert new_r.revision == 2
        assert new_r.supersedes_return_id == original_id
        assert new_r.body == {"rev": 2}
        assert r.superseded_by_return_id == new_r.id

    def test_already_superseded(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r1 = _make_draft(
            tenant["id"],
            d.id,
            period_close_id=p.id,
            start=date(2026, 10, 1),
            end=date(2026, 10, 31),
        )
        r2 = _make_draft(
            tenant["id"],
            d.id,
            period_close_id=p.id,
            start=date(2026, 9, 1),
            end=date(2026, 9, 30),
        )
        r1.status = "ready_for_review"
        r1.superseded_by_return_id = r2.id
        _db.session.flush()
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.regenerate(r1, body={"x": 1})
        assert exc.value.code == "already_superseded"


# ---------------------------------------------------------------------------
# repoint_period_close
# ---------------------------------------------------------------------------


class TestRepointPeriodClose:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        r.is_stale = True
        _db.session.flush()
        ReturnService.repoint_period_close(r, period_close_id=p.id)
        assert r.period_close_id == p.id
        assert r.is_stale is False

    def test_not_draft(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "ready_for_review"
        _db.session.flush()
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.repoint_period_close(r, period_close_id=p.id)
        assert exc.value.code == "not_draft"

    def test_missing_period_close(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.repoint_period_close(r, period_close_id=None)
        assert exc.value.code == "missing_period_close"

    def test_period_close_not_found(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.repoint_period_close(r, period_close_id=999999)
        assert exc.value.code == "period_close_not_found"

    def test_period_close_not_closed(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_open_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.repoint_period_close(r, period_close_id=p.id)
        assert exc.value.code == "period_close_not_closed"


# ---------------------------------------------------------------------------
# mark_ready_for_review
# ---------------------------------------------------------------------------


class TestMarkReadyForReview:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert r.status == "ready_for_review"
        assert r.period_close_id == p.id

    def test_stale_regenerate(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        r.is_stale = True
        _db.session.flush()
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert exc.value.code == "stale_regenerate"

    def test_invalid_transition(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "approved"
        _db.session.flush()
        with pytest.raises(InvalidTransition) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert exc.value.code == "invalid_transition"

    def test_empty_body(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, body={})
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert exc.value.code == "empty_body"

    def test_missing_period_close(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=None)
        assert exc.value.code == "missing_period_close"

    def test_period_close_not_found(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=999999)
        assert exc.value.code == "period_close_not_found"

    def test_period_close_not_closed(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_open_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert exc.value.code == "period_close_not_closed"


# ---------------------------------------------------------------------------
# approve
# ---------------------------------------------------------------------------


class TestApprove:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "ready_for_review"
        _db.session.flush()
        ReturnService.approve(r, approver=users[0])
        assert r.status == "approved"
        assert r.approved_by == users[0].id
        assert r.approved_at is not None

    def test_invalid_transition_wrong_status(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(InvalidTransition) as exc:
            ReturnService.approve(r, approver=users[0])
        assert exc.value.code == "invalid_transition"

    def test_approver_lacks_permission(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "ready_for_review"
        _db.session.flush()
        with pytest.raises(ApprovalError) as exc:
            ReturnService.approve(r, approver=None)
        assert exc.value.code == "approver_lacks_permission"


# ---------------------------------------------------------------------------
# submit
# ---------------------------------------------------------------------------


class TestSubmit:
    def _approved_return(self, db_session, tenant, users):
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "approved"
        r.approved_by = users[0].id
        r.approved_at = _T
        _db.session.flush()
        return r

    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        r = self._approved_return(db_session, tenant, users)
        sub = ReturnService.submit(r, submitter=users[1])
        assert r.status == "submitted"
        assert sub.id is not None
        assert sub.submitted_by == users[1].id
        assert sub.approved_by == users[0].id
        assert sub.revision_at_submission == r.revision

    def test_invalid_transition(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(InvalidTransition) as exc:
            ReturnService.submit(r, submitter=users[1])
        assert exc.value.code == "invalid_transition"

    def test_approval_required(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "approved"
        # approved_by left NULL deliberately
        _db.session.flush()
        with pytest.raises(ApprovalError) as exc:
            ReturnService.submit(r, submitter=users[1])
        assert exc.value.code == "approval_required"

    def test_self_approval_refused(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "approved"
        r.approved_by = users[0].id
        r.approved_at = _T
        _db.session.flush()
        with pytest.raises(ApprovalError) as exc:
            ReturnService.submit(r, submitter=users[0])
        assert exc.value.code == "self_approval_refused"


# ---------------------------------------------------------------------------
# acknowledge
# ---------------------------------------------------------------------------


class TestAcknowledge:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        _make_submission(tenant["id"], r.id, users=users)
        r.status = "submitted"
        _db.session.flush()
        ReturnService.acknowledge(r, ack_ref="UMRA-REF-001")
        assert r.status == "acknowledged"
        sub = ReturnSubmission.query.filter_by(return_id=r.id).one()
        assert sub.acknowledgement_ref == "UMRA-REF-001"
        assert sub.acknowledged_at is not None

    def test_invalid_transition(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(InvalidTransition) as exc:
            ReturnService.acknowledge(r, ack_ref="X")
        assert exc.value.code == "invalid_transition"

    def test_no_submission(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        r.status = "submitted"
        with _db.session.no_autoflush:
            with pytest.raises(RegulatoryError) as exc:
                ReturnService.acknowledge(r, ack_ref="X")
            assert exc.value.code == "no_submission"


# ---------------------------------------------------------------------------
# reject
# ---------------------------------------------------------------------------


class TestReject:
    def test_happy(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])
        r = _make_draft(tenant["id"], d.id, period_close_id=p.id)
        sub = _make_submission(tenant["id"], r.id, users=users)
        r.status = "submitted"
        _db.session.flush()
        ReturnService.reject(r, reason="figures incorrect")
        assert r.status == "draft"
        _db.session.refresh(sub)
        assert sub.rejection_reason == "figures incorrect"
        assert sub.rejected_at is not None

    def test_missing_reason(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(RegulatoryError) as exc:
            ReturnService.reject(r, reason="   ")
        assert exc.value.code == "missing_reason"

    def test_invalid_transition(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        with pytest.raises(InvalidTransition) as exc:
            ReturnService.reject(r, reason="fix it")
        assert exc.value.code == "invalid_transition"

    def test_no_submission(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft(tenant["id"], d.id)
        r.status = "submitted"
        with _db.session.no_autoflush:
            with pytest.raises(InvalidTransition) as exc:
                ReturnService.reject(r, reason="fix it")
            assert exc.value.code == "no_submission"


# ---------------------------------------------------------------------------
# mark_stale
# ---------------------------------------------------------------------------


class TestMarkStale:
    def test_none_returns_zero(self, db_session, tenant):
        _set_tenant(tenant["id"])
        assert ReturnService.mark_stale(None) == 0

    def test_marks_matching_only(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        p1 = _make_closed_period(tenant["id"], label="Oct 2026")
        p2 = _make_closed_period(
            tenant["id"],
            label="Sep 2026",
            start=date(2026, 9, 1),
            end=date(2026, 9, 30),
        )
        r1 = _make_draft(
            tenant["id"],
            d.id,
            period_close_id=p1.id,
            start=date(2026, 10, 1),
            end=date(2026, 10, 31),
        )
        r2 = _make_draft(
            tenant["id"],
            d.id,
            period_close_id=p2.id,
            start=date(2026, 9, 1),
            end=date(2026, 9, 30),
        )
        count = ReturnService.mark_stale(p1.id)
        assert count == 1
        _db.session.refresh(r1)
        _db.session.refresh(r2)
        assert r1.is_stale is True
        assert r2.is_stale is False

    def test_zero_when_no_returns(self, db_session, tenant):
        _set_tenant(tenant["id"])
        p = _make_closed_period(tenant["id"])
        assert ReturnService.mark_stale(p.id) == 0


# ---------------------------------------------------------------------------
# End-to-end pipeline
# ---------------------------------------------------------------------------


class TestFullPipeline:
    def test_draft_to_acknowledged(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])

        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            body={"assets": 100, "liabilities": 80},
        )
        ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        assert r.status == "ready_for_review"

        ReturnService.approve(r, approver=users[0])
        assert r.status == "approved"

        sub = ReturnService.submit(r, submitter=users[1])
        assert r.status == "submitted"
        assert sub.submitted_by == users[1].id
        assert sub.approved_by == users[0].id

        ReturnService.acknowledge(r, ack_ref="UMRA-REF-E2E")
        assert r.status == "acknowledged"

    def test_reject_then_regenerate_then_resubmit(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d = _make_definition(tenant["id"])
        p = _make_closed_period(tenant["id"])

        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            body={"assets": 100},
        )
        ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        ReturnService.approve(r, approver=users[0])
        ReturnService.submit(r, submitter=users[1])

        ReturnService.reject(r, reason="balance wrong")
        assert r.status == "draft"

        # After rejection, body is no longer frozen (D2 amended)
        ReturnService.regenerate(r, body={"assets": 105})
        assert r.body == {"assets": 105}

        ReturnService.mark_ready_for_review(r, period_close_id=p.id)
        # A second approval needs a second distinct approver
        ReturnService.approve(r, approver=users[0])
        ReturnService.submit(r, submitter=users[1])
        assert r.status == "submitted"


# ---------------------------------------------------------------------------
# Period reopen hook
# ---------------------------------------------------------------------------


class TestPeriodReopenHook:
    """PeriodCloseService.reopen() must invalidate dependent returns.

    docs/31_phase9_plan.md hard rule: reopening a closed period flips
    every Return referencing it to is_stale=True (A3). mark_stale does
    not filter by status - drafts go stale too, which forces
    repoint_period_close before mark_ready_for_review.
    """

    def test_reopen_marks_dependent_returns_stale(self, db_session, tenant):
        from app.tenants.accounting.services.period_close_service import (
            PeriodCloseService,
        )

        _set_tenant(tenant["id"])
        users = _ensure_users(db_session)
        d1 = _make_definition(tenant["id"], code="TEST_RET_A")
        d2 = _make_definition(tenant["id"], code="TEST_RET_B")
        p = _make_closed_period(tenant["id"])

        submitted = _make_draft(tenant["id"], d1.id, period_close_id=p.id)
        _make_submission(tenant["id"], submitted.id, users=users)
        submitted.status = "submitted"
        draft = _make_draft(tenant["id"], d2.id, period_close_id=p.id)
        _db.session.flush()
        assert submitted.is_stale is False
        assert draft.is_stale is False

        PeriodCloseService.reopen(
            period=p,
            user=users[0],
            reason="Testing reopen invalidation hook",
        )

        # mark_stale uses synchronize_session=False; refresh to see the
        # DB-level update reflected on the ORM instances.
        _db.session.refresh(submitted)
        _db.session.refresh(draft)
        assert submitted.is_stale is True
        assert draft.is_stale is True
