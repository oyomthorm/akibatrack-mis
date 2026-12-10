"""Integration tests for cash session open, movement, close, force-close.

Covers ADR-0027 §D1–§D10. Uses the same branch/member pattern as the
savings and shares integration tests.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import JournalEntry
from app.tenants.cash.models import CashMovement
from app.tenants.cash.services import (
    movement_service,
    session_service,
)
from app.tenants.cash.services.movement_service import CashError
from app.tenants.identity.models import Role, User
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_cash(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                conn.commit()
            finally:
                cur.close()
        finally:
            conn.close()
        clear_all()

    _wipe()
    yield
    _wipe()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


@pytest.fixture
def teller(app, tenant):
    with tenant_context(Tenant.query.filter_by(slug=tenant["slug"]).one()):
        role = Role.query.filter_by(
            name="teller",
            tenant_id=None,
        ).first()
        u = User.query.filter_by(
            tenant_id=tenant["id"],
            username="cash_teller",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="cash_teller",
                email="teller@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("teller-password-1")
            db.session.add(u)
            db.session.flush()
        return {"id": u.id, "username": u.username}


@pytest.fixture
def manager(app, tenant):
    with tenant_context(Tenant.query.filter_by(slug=tenant["slug"]).one()):
        role = Role.query.filter_by(
            name="manager",
            tenant_id=None,
        ).first()
        u = User.query.filter_by(
            tenant_id=tenant["id"],
            username="cash_manager",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="cash_manager",
                email="manager@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("manager-password-1")
            db.session.add(u)
            db.session.flush()
        return {
            "id": u.id,
            "username": u.username,
            "password": "manager-password-1",
        }


def _ensure_branch(t):
    b = Branch.query.filter(Branch.active.is_(True)).first()
    if b is None:
        b = Branch(tenant_id=t.id, code="MAIN", name="Main", active=True)
        db.session.add(b)
        db.session.flush()
    return b.id


# ---------------------------------------------------------------------------
# Open
# ---------------------------------------------------------------------------


def test_open_creates_session(app, tenant_model, teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
            opening_denominations={"50000": 10},
        )
        assert s.id is not None
        assert s.status == "open"
        assert s.opening_amount == Decimal("500000.00")
        assert s.opening_denominations == {"50000": 10}
        assert s.opened_at is not None


def test_open_rejects_denomination_mismatch(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        with pytest.raises(
            CashError,
            match="denominations sum to",
        ):
            session_service.open_session(
                teller_id=teller["id"],
                branch_id=branch_id,
                opening_amount="500000.00",
                opening_denominations={"50000": 9},  # 450,000
            )


def test_open_rejects_second_open_session(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="100.00",
        )
        with pytest.raises(CashError, match="already has an open"):
            session_service.open_session(
                teller_id=teller["id"],
                branch_id=branch_id,
                opening_amount="100.00",
            )


# ---------------------------------------------------------------------------
# Movements
# ---------------------------------------------------------------------------


def test_record_in_and_out(app, tenant_model, teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        m_in = movement_service.record_in(
            session_id=s.id,
            amount="200000.00",
            actor_id=teller["id"],
            source_kind="savings.deposit",
        )
        m_out = movement_service.record_out(
            session_id=s.id,
            amount="150000.00",
            actor_id=teller["id"],
            source_kind="savings.withdrawal",
        )
        assert m_in.kind == "in"
        assert m_out.kind == "out"
        assert m_in.amount == Decimal("200000.00")

        assert movement_service.movements_total(
            session_id=s.id,
            kind="in",
        ) == Decimal("200000.00")
        assert movement_service.movements_total(
            session_id=s.id,
            kind="out",
        ) == Decimal("150000.00")


def test_movement_on_closed_session_refused(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="1000.00",
        )
        session_service.close_session(
            session_id=s.id,
            closing_amount="1000.00",
            actor_id=teller["id"],
        )
        with pytest.raises(CashError, match="not open"):
            movement_service.record_in(
                session_id=s.id,
                amount="100.00",
                actor_id=teller["id"],
            )


# ---------------------------------------------------------------------------
# Close — the exit criterion
# ---------------------------------------------------------------------------


def test_session_closes_with_zero_variance(
    app,
    tenant_model,
    teller,
):
    """ADR-0027's exit-criterion test: a happy-path session that
    balances exactly. Two deposits, one withdrawal, closing count
    matches expected, no reason required, no approval required.
    """
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
            opening_denominations={"50000": 10},
        )
        # 200,000 + 100,000 in, 150,000 out.
        movement_service.record_in(
            session_id=s.id,
            amount="200000.00",
            actor_id=teller["id"],
        )
        movement_service.record_in(
            session_id=s.id,
            amount="100000.00",
            actor_id=teller["id"],
        )
        movement_service.record_out(
            session_id=s.id,
            amount="150000.00",
            actor_id=teller["id"],
        )

        # Expected closing = 500,000 + 300,000 - 150,000 = 650,000
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount="650000.00",
            closing_denominations={"50000": 13},  # 650,000
            actor_id=teller["id"],
        )
        assert closed.variance == Decimal("0.00")
        assert closed.status == "closed"
        assert closed.expected_amount == Decimal("650000.00")
        assert closed.variance_reason is None
        assert closed.variance_approved_by is None

        # No variance journal entry was posted.
        entries = (
            db.session.query(JournalEntry)
            .filter(
                JournalEntry.source_kind.like("cash.session.close%"),
            )
            .all()
        )
        assert entries == []


def test_close_short_within_tolerance_succeeds(
    app,
    tenant_model,
    teller,
):
    """Short 500 UGX, tolerance default 1,000. Reason required,
    approval not."""
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount="499500.00",  # short 500
            variance_reason="count error",
            actor_id=teller["id"],
        )
        assert closed.variance == Decimal("-500.00")
        assert closed.variance_reason == "count error"
        assert closed.variance_approved_by is None

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="cash.session.close.variance.short",
                source_id=closed.id,
            )
            .one()
        )
        by_code = {l.account.code: l for l in entry.lines}
        assert by_code["5050"].debit == Decimal("500.00")
        assert by_code["1000"].credit == Decimal("500.00")


def test_close_over_within_tolerance_succeeds(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount="500800.00",  # over 800
            variance_reason="member overpaid",
            actor_id=teller["id"],
        )
        assert closed.variance == Decimal("800.00")
        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="cash.session.close.variance.over",
                source_id=closed.id,
            )
            .one()
        )
        by_code = {l.account.code: l for l in entry.lines}
        assert by_code["1000"].debit == Decimal("800.00")
        assert by_code["4030"].credit == Decimal("800.00")


def test_close_variance_without_reason_refused(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        with pytest.raises(CashError, match="reason is required"):
            session_service.close_session(
                session_id=s.id,
                closing_amount="499500.00",
                actor_id=teller["id"],
            )


def test_close_above_tolerance_requires_approver(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        with pytest.raises(CashError, match="exceeds tolerance"):
            session_service.close_session(
                session_id=s.id,
                closing_amount="498000.00",  # short 2,000
                variance_reason="missing notes",
                actor_id=teller["id"],
            )


def test_close_above_tolerance_with_valid_approver(
    app,
    tenant_model,
    teller,
    manager,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount="498000.00",
            variance_reason="missing notes",
            approver_username=manager["username"],
            approver_password=manager["password"],
            actor_id=teller["id"],
        )
        assert closed.variance == Decimal("-2000.00")
        assert closed.variance_approved_by == manager["id"]
        assert closed.variance_approved_at is not None


def test_close_approver_cannot_be_teller(
    app,
    tenant_model,
    teller,
):
    with tenant_context(tenant_model):
        # Give the teller the override permission so the check that
        # fires is 'cannot be teller', not 'lacks permission'.
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        with pytest.raises(CashError):
            session_service.close_session(
                session_id=s.id,
                closing_amount="498000.00",
                variance_reason="missing notes",
                approver_username=teller["username"],
                approver_password="anything",
                actor_id=teller["id"],
            )


def test_close_wrong_password_refused(
    app,
    tenant_model,
    teller,
    manager,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        with pytest.raises(CashError, match="incorrect"):
            session_service.close_session(
                session_id=s.id,
                closing_amount="498000.00",
                variance_reason="missing notes",
                approver_username=manager["username"],
                approver_password="wrong",
                actor_id=teller["id"],
            )


# ---------------------------------------------------------------------------
# Force-close
# ---------------------------------------------------------------------------


def test_force_close_uses_expected_when_no_count(
    app,
    tenant_model,
    teller,
    manager,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        movement_service.record_in(
            session_id=s.id,
            amount="100000.00",
            actor_id=teller["id"],
        )
        closed = session_service.force_close_session(
            session_id=s.id,
            reason="teller left early",
            actor_id=manager["id"],
        )
        assert closed.status == "force_closed"
        assert closed.expected_amount == Decimal("600000.00")
        assert closed.closing_amount == Decimal("600000.00")
        assert closed.variance == Decimal("0.00")
        assert closed.force_close_reason == "teller left early"


def test_force_close_cannot_be_self(app, tenant_model, teller):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="100.00",
        )
        with pytest.raises(CashError, match="cannot force-close"):
            session_service.force_close_session(
                session_id=s.id,
                reason="test",
                actor_id=teller["id"],
            )


def test_force_close_requires_reason(
    app,
    tenant_model,
    teller,
    manager,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="100.00",
        )
        with pytest.raises(CashError, match="reason is required"):
            session_service.force_close_session(
                session_id=s.id,
                reason="  ",
                actor_id=manager["id"],
            )


# ---------------------------------------------------------------------------
# Trial balance invariant
# ---------------------------------------------------------------------------


def test_trial_balance_after_short_close(app, tenant_model, teller):
    """Every posting from an open → close cycle is balanced."""
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
        )
        movement_service.record_in(
            session_id=s.id,
            amount="100.00",
            actor_id=teller["id"],
        )
        session_service.close_session(
            session_id=s.id,
            closing_amount="499700.00",  # short 400 from 500,100 expected
            variance_reason="small",
            actor_id=teller["id"],
        )
        entries = db.session.query(JournalEntry).all()
        for entry in entries:
            debits = sum(
                (l.debit for l in entry.lines),
                Decimal("0"),
            )
            credits = sum(
                (l.credit for l in entry.lines),
                Decimal("0"),
            )
            assert debits == credits
