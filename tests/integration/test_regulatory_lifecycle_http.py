"""HTTP tests for the regulatory return lifecycle (Phase 9 Part 1d).

Service-layer transitions are tested in app/tenants/regulatory/tests/.
This file tests the HTTP wrapping: routes registered, permission gates,
templates render, form submissions commit the expected state changes.

Note on ck_returns_draft_no_close: non-draft returns require a non-null
period_close_id. Tests that seed ready_for_review / approved / submitted
returns therefore seed a closed AccountingPeriod first and pass it in.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timezone

import pytest
from sqlalchemy import text

from app.core.tenancy.context import set_tenant
from app.extensions import db as _db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.identity.models import Role, User
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnSubmission,
)


def _set_tenant_ctx(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
    obj = _db.session.get(Tenant, tenant_id)
    set_tenant(obj)


def _make_definition(code):
    d = ReturnDefinition(
        tenant_id=None,
        code=code,
        name=f"Test lifecycle {code}",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_closed_period(tenant_id, user_id):
    """Closed AccountingPeriod covering Jan 2026 (return period_end uses this)."""
    p = AccountingPeriod(
        tenant_id=tenant_id,
        period_type="month",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        label="2026-01",
        status="closed",
        closed_at=datetime.now(UTC),
        closed_by_user_id=user_id,
    )
    _db.session.add(p)
    _db.session.flush()
    return p


def _make_return(tenant_id, definition, status="draft", approved_by=None, close_id=None):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition.id,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        period_close_id=close_id,
        status=status,
        body={"f": "v"},
        revision=1,
        approved_by=approved_by,
        approved_at=datetime.now(UTC) if approved_by else None,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _manager_user(tenant_id, username):
    """Create a distinct manager user (for approved_by in submit tests)."""
    role = Role.query.filter_by(name="manager", tenant_id=None).first()
    if role is None:
        pytest.skip("manager role not seeded")
    u = User(
        tenant_id=tenant_id,
        username=username,
        email=f"{username}@test.example",
        role_id=role.id,
        active=True,
        token_version=1,
        password_hash="$argon2id$v=19$m=65536,t=3,p=4$placeholder$placeholder",
    )
    _db.session.add(u)
    _db.session.flush()
    return u


@pytest.fixture(autouse=True)
def _promote_http_user(app, tenant, seed_user, http_client):
    """Ensure http_client's user has regulatory.approve for lifecycle tests.

    The seed_user's role may or may not already be tenant_admin/manager.
    Setting it explicitly removes ambiguity. Flask-Login reloads the user
    on each request, so the role change takes effect for subsequent calls.
    """
    _set_tenant_ctx(tenant["id"])
    role = Role.query.filter_by(name="tenant_admin", tenant_id=None).first()
    if role is None:
        pytest.skip("tenant_admin role not seeded")
    u = _db.session.get(User, seed_user["id"])
    if u is None:
        pytest.skip("seed_user not found")
    if u.role_id != role.id:
        u.role_id = role.id
    _db.session.commit()


# ---------------------------------------------------------------------------
# Detail page
# ---------------------------------------------------------------------------


def test_detail_page_renders(app, tenant, http_client):
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_lifecycle_detail")
    r = _make_return(tenant["id"], defn, status="draft")
    _db.session.commit()

    resp = http_client.get(f"/regulatory/returns/{r.id}")
    assert resp.status_code == 200
    assert b"sacco.test_lifecycle_detail" in resp.data
    assert b"Submission history" in resp.data


def test_detail_page_404_for_unknown_id(app, tenant, http_client):
    resp = http_client.get("/regulatory/returns/999999")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Ready-for-review
# ---------------------------------------------------------------------------


def test_ready_for_review_transitions_draft(app, tenant, seed_user, http_client):
    _set_tenant_ctx(tenant["id"])
    _make_closed_period(tenant["id"], seed_user["id"])
    defn = _make_definition("sacco.test_rfr")
    r = _make_return(tenant["id"], defn, status="draft")
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/ready-for-review",
        follow_redirects=False,
    )
    assert resp.status_code == 302

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "ready_for_review"
    assert r2.period_close_id is not None


# ---------------------------------------------------------------------------
# Approve
# ---------------------------------------------------------------------------


def test_approve_transitions_ready_for_review(app, tenant, seed_user, http_client):
    _set_tenant_ctx(tenant["id"])
    close = _make_closed_period(tenant["id"], seed_user["id"])
    defn = _make_definition("sacco.test_approve")
    r = _make_return(
        tenant["id"],
        defn,
        status="ready_for_review",
        close_id=close.id,
    )
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code == 302

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "approved"
    assert r2.approved_by is not None


def test_approve_from_draft_refused(app, tenant, http_client):
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_approve_draft")
    r = _make_return(tenant["id"], defn, status="draft")
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code == 302  # redirect with flash

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "draft"


# ---------------------------------------------------------------------------
# Submit
# ---------------------------------------------------------------------------


def test_submit_transitions_approved_creates_submission(
    app,
    tenant,
    seed_user,
    http_client,
):
    _set_tenant_ctx(tenant["id"])
    close = _make_closed_period(tenant["id"], seed_user["id"])
    approver = _manager_user(tenant["id"], "submit_approver_a")
    defn = _make_definition("sacco.test_submit")
    r = _make_return(
        tenant["id"],
        defn,
        status="approved",
        approved_by=approver.id,
        close_id=close.id,
    )
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code == 302

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "submitted"
    subs = ReturnSubmission.query.filter_by(return_id=r.id).all()
    assert len(subs) == 1
    assert subs[0].acknowledgement_ref is None
    assert subs[0].rejection_reason is None


def test_submit_from_draft_refused(app, tenant, http_client):
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_submit_draft")
    r = _make_return(tenant["id"], defn, status="draft")
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code == 302

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "draft"


# ---------------------------------------------------------------------------
# Acknowledge
# ---------------------------------------------------------------------------


def test_acknowledge_captures_ref(app, tenant, seed_user, http_client):
    _set_tenant_ctx(tenant["id"])
    close = _make_closed_period(tenant["id"], seed_user["id"])
    approver = _manager_user(tenant["id"], "ack_approver_a")
    defn = _make_definition("sacco.test_ack")
    r = _make_return(
        tenant["id"],
        defn,
        status="submitted",
        approved_by=approver.id,
        close_id=close.id,
    )
    sub = ReturnSubmission(
        tenant_id=tenant["id"],
        return_id=r.id,
        submitted_at=datetime.now(UTC),
        submitted_by=seed_user["id"],
        approved_by=approver.id,
        revision_at_submission=1,
    )
    _db.session.add(sub)
    _db.session.commit()

    resp = http_client.post(
        f"/regulatory/returns/{r.id}/acknowledge",
        data={"ack_ref": "UMRA-2026-0042"},
        follow_redirects=False,
    )
    assert resp.status_code == 302

    _set_tenant_ctx(tenant["id"])
    r2 = _db.session.get(Return, r.id)
    assert r2.status == "acknowledged"
    subs = ReturnSubmission.query.filter_by(return_id=r.id).all()
    acknowledged = [s for s in subs if s.acknowledgement_ref]
    assert len(acknowledged) == 1
    assert acknowledged[0].acknowledgement_ref == "UMRA-2026-0042"
