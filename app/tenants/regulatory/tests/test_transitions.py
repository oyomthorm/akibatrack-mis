"""State machine tests for regulatory returns (Phase 9 Part 1a).

Covers transitions.py in isolation: pure transition matrix, freeze
predicate, reject-reopen guard, ORM body-write listener. Service-layer
tests (ReturnService) live in test_service.py.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnSubmission,
)
from app.tenants.regulatory.transitions import (
    _STALE_BLOCKED_TRANSITIONS,
    ALLOWED_TRANSITIONS,
    REJECT_REOPEN,
    FrozenReturnError,
    InvalidTransition,
    assert_reject_reopen,
    assert_transition,
    can_transition,
    is_frozen,
    latest_submission,
)

STATES = ["draft", "ready_for_review", "approved", "submitted", "acknowledged"]
_T = datetime(2026, 10, 31, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _set_tenant(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def _make_definition(tenant_id):
    d = ReturnDefinition(
        tenant_id=tenant_id,
        code="TEST_RET",
        name="Test Return",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_draft_return(tenant_id, definition_id, *, start=None, end=None):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition_id,
        period_start=start or date(2026, 10, 1),
        period_end=end or date(2026, 10, 31),
        status="draft",
        body={"x": 1},
        revision=1,
        is_stale=False,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _distinct_user_ids(db_session, count=2):
    """Ensure `count` distinct users exist; return their ids.

    The seed guarantees only one user (created by the `tenant` fixture).
    Tests that need distinct submitter/approver create platform-scoped
    extras here. Platform users (tenant_id IS NULL) are permitted by RLS
    because `users` is in NULLABLE_TENANT_TABLES. Rows are wiped between
    tests by _wipe_tenant_tables, so this is idempotent across runs.
    """
    from app.tenants.identity.models import Role, User

    users = User.query.filter(User.deleted_at.is_(None)).limit(count).all()
    if len(users) >= count:
        return [u.id for u in users[:count]]
    role = Role.query.filter_by(name="manager", tenant_id=None).first()
    if role is None:
        pytest.skip("no system 'manager' role seeded")
    while len(users) < count:
        n = len(users) + 1
        u = User(
            tenant_id=None,
            username=f"reg_tx_platform_{n}",
            email=f"reg_tx_platform_{n}@test.local",
            role_id=role.id,
            active=True,
        )
        u.set_password("reg-test-password-1")
        db_session.add(u)
        db_session.flush()
        users.append(u)
    return [u.id for u in users[:count]]


def _make_submission(
    tenant_id, return_id, *, users, rejection_reason=None, acknowledgement_ref=None
):
    sub = ReturnSubmission(
        tenant_id=tenant_id,
        return_id=return_id,
        submitted_at=_T,
        submitted_by=users[0],
        approved_by=users[1],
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


def _stub(status, *, is_stale=False, id_=None, superseded_by=None):
    s = type("S", (), {})()
    s.status = status
    s.is_stale = is_stale
    s.id = id_
    s.superseded_by_return_id = superseded_by
    return s


def _legal_pairs():
    return [(s, t) for s, ts in ALLOWED_TRANSITIONS.items() for t in ts]


def _all_pairs():
    return [(s, t) for s in STATES for t in STATES]


def _illegal_pairs():
    legal = set(_legal_pairs())
    return [p for p in _all_pairs() if p not in legal]


# ---------------------------------------------------------------------------
# Structural constants
# ---------------------------------------------------------------------------


class TestStructure:
    def test_five_states(self):
        assert set(ALLOWED_TRANSITIONS.keys()) == set(STATES)

    def test_transition_values(self):
        assert ALLOWED_TRANSITIONS["draft"] == frozenset({"ready_for_review"})
        assert ALLOWED_TRANSITIONS["ready_for_review"] == frozenset({"approved", "draft"})
        assert ALLOWED_TRANSITIONS["approved"] == frozenset({"submitted", "draft"})
        assert ALLOWED_TRANSITIONS["submitted"] == frozenset({"acknowledged"})
        assert ALLOWED_TRANSITIONS["acknowledged"] == frozenset()

    def test_reject_reopen_constant(self):
        assert REJECT_REOPEN == ("submitted", "draft")

    def test_stale_blocked_edges(self):
        assert (
            frozenset(
                {
                    ("draft", "ready_for_review"),
                    ("approved", "submitted"),
                }
            )
            == _STALE_BLOCKED_TRANSITIONS
        )


# ---------------------------------------------------------------------------
# can_transition / assert_transition
# ---------------------------------------------------------------------------


class TestCanTransition:
    @pytest.mark.parametrize("current,target", _legal_pairs())
    def test_legal_true(self, current, target):
        assert can_transition(_stub(current), target) is True

    @pytest.mark.parametrize("current,target", _illegal_pairs())
    def test_illegal_false(self, current, target):
        assert can_transition(_stub(current), target) is False

    @pytest.mark.parametrize("current,target", sorted(_STALE_BLOCKED_TRANSITIONS))
    def test_stale_blocks(self, current, target):
        assert can_transition(_stub(current, is_stale=True), target) is False

    @pytest.mark.parametrize(
        "current,target",
        [p for p in _legal_pairs() if p not in _STALE_BLOCKED_TRANSITIONS],
    )
    def test_stale_does_not_block_others(self, current, target):
        assert can_transition(_stub(current, is_stale=True), target) is True


class TestAssertTransition:
    @pytest.mark.parametrize("current,target", _legal_pairs())
    def test_legal_ok(self, current, target):
        assert_transition(_stub(current), target)

    @pytest.mark.parametrize("current,target", _illegal_pairs())
    def test_illegal_raises(self, current, target):
        with pytest.raises(InvalidTransition) as exc:
            assert_transition(_stub(current), target)
        assert exc.value.code == "invalid_transition"

    @pytest.mark.parametrize("current,target", sorted(_STALE_BLOCKED_TRANSITIONS))
    def test_stale_raises_stale_regenerate(self, current, target):
        with pytest.raises(InvalidTransition) as exc:
            assert_transition(_stub(current, is_stale=True), target)
        assert exc.value.code == "stale_regenerate"


# ---------------------------------------------------------------------------
# latest_submission (DB)
# ---------------------------------------------------------------------------


class TestLatestSubmission:
    def test_none_id_returns_none(self):
        assert latest_submission(_stub("draft", id_=None)) is None

    def test_no_submissions_returns_none(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        assert latest_submission(r) is None

    def test_one_submission(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        sub = _make_submission(tenant["id"], r.id, users=users)
        got = latest_submission(r)
        assert got is not None and got.id == sub.id

    def test_multiple_returns_highest_id(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        s1 = _make_submission(tenant["id"], r.id, users=users, rejection_reason="r1")
        s2 = _make_submission(tenant["id"], r.id, users=users, rejection_reason="r2")
        s3 = _make_submission(tenant["id"], r.id, users=users)
        got = latest_submission(r)
        assert got.id == s3.id and s3.id > s2.id > s1.id


# ---------------------------------------------------------------------------
# is_frozen (DB)
# ---------------------------------------------------------------------------


class TestIsFrozen:
    def test_none_id_not_frozen(self):
        assert is_frozen(_stub("draft", id_=None)) is False

    def test_superseded_frozen(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r1 = _make_draft_return(tenant["id"], d.id)
        r2 = _make_draft_return(
            tenant["id"],
            d.id,
            start=date(2026, 9, 1),
            end=date(2026, 9, 30),
        )
        r1.superseded_by_return_id = r2.id
        _db.session.flush()
        assert is_frozen(r1) is True

    def test_no_submissions_not_frozen(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        assert is_frozen(r) is False

    def test_non_rejected_sub_freezes(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users)
        assert is_frozen(r) is True

    def test_only_rejected_releases(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users, rejection_reason="bad")
        assert is_frozen(r) is False

    def test_mixed_non_rejected_wins(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users, rejection_reason="r1")
        _make_submission(tenant["id"], r.id, users=users)
        assert is_frozen(r) is True


# ---------------------------------------------------------------------------
# assert_reject_reopen (DB)
# ---------------------------------------------------------------------------


class TestAssertRejectReopen:
    @pytest.mark.parametrize(
        "status",
        ["draft", "ready_for_review", "approved", "acknowledged"],
    )
    def test_wrong_status(self, status):
        with pytest.raises(InvalidTransition) as exc:
            assert_reject_reopen(_stub(status))
        assert exc.value.code == "invalid_transition"

    def test_submitted_no_submission(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        r.status = "submitted"
        with _db.session.no_autoflush:
            with pytest.raises(InvalidTransition) as exc:
                assert_reject_reopen(r)
            assert exc.value.code == "no_submission"

    def test_submitted_clean_passes(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users)
        r.status = "submitted"
        with _db.session.no_autoflush:
            assert_reject_reopen(r)

    def test_already_acknowledged(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users, acknowledgement_ref="ACK-1")
        r.status = "submitted"
        with _db.session.no_autoflush:
            with pytest.raises(InvalidTransition) as exc:
                assert_reject_reopen(r)
            assert exc.value.code == "already_acknowledged"

    def test_already_rejected(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users, rejection_reason="fix")
        r.status = "submitted"
        with _db.session.no_autoflush:
            with pytest.raises(InvalidTransition) as exc:
                assert_reject_reopen(r)
            assert exc.value.code == "already_rejected"


# ---------------------------------------------------------------------------
# _guard_body_update (ORM event listener)
# ---------------------------------------------------------------------------


class TestBodyFreezeGuard:
    def test_body_change_unfrozen_allowed(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        r.body = {"x": 2}
        _db.session.flush()

    def test_body_change_superseded_raises(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        r1 = _make_draft_return(tenant["id"], d.id)
        r2 = _make_draft_return(
            tenant["id"],
            d.id,
            start=date(2026, 9, 1),
            end=date(2026, 9, 30),
        )
        r1.superseded_by_return_id = r2.id
        _db.session.flush()
        r1.body = {"x": 2}
        with pytest.raises(FrozenReturnError):
            _db.session.flush()
        _db.session.rollback()

    def test_body_change_with_non_rejected_sub_raises(
        self,
        db_session,
        tenant,
    ):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users)
        r.body = {"x": 2}
        with pytest.raises(FrozenReturnError):
            _db.session.flush()
        _db.session.rollback()

    def test_body_change_rejected_only_allowed(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users, rejection_reason="fix")
        r.body = {"x": 2}
        _db.session.flush()

    def test_non_body_change_frozen_allowed(self, db_session, tenant):
        _set_tenant(tenant["id"])
        users = _distinct_user_ids(db_session)
        d = _make_definition(tenant["id"])
        r = _make_draft_return(tenant["id"], d.id)
        _make_submission(tenant["id"], r.id, users=users)
        r.is_stale = True
        _db.session.flush()
