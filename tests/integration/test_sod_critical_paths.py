"""ADR-0058 D4 critical-path dual-control tests.

Covers all three critical paths (period close, DSR erase, DSR export)
end-to-end at the HTTP layer. Proves the two-step flow works, that
`approved_by_user_id` is recorded on success, and that self-approval
is refused. Uses the `admin_client`-style fixture (tenant_admin
initiator) plus a distinct approver:
  - period close: accountant (holds period.close, ADR-0044 §D11)
  - DSR erase / export: manager (holds members.pii.erase + export,
    ADR-0051 D11)

Both `approved_by_user_id` columns were added in migration 0065.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.extensions import db
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.members.models import Member, MemberDsrRequest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def admin_client(app, tenant, seed_user):
    """Promoted-role client (tenant_admin initiator) with Host header."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            role = Role.query.filter_by(
                name="tenant_admin",
                tenant_id=None,
            ).first()
            assert role is not None, "tenant_admin role not seeded"
            u = db.session.get(User, seed_user["id"])
            u.role_id = role.id
            db.session.commit()
        finally:
            clear_tenant()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    raw_client = app.test_client()
    login = raw_client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), login.data[:300]

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(raw_client, host)


def _create_approver(app, tenant, *, username, role_name, password="test-password-1"):
    """Create or reset an approver user with the given role. Returns id."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            role = Role.query.filter_by(
                name=role_name,
                tenant_id=None,
            ).first()
            assert role is not None, f"{role_name} role not seeded"
            u = User.query.filter_by(
                tenant_id=tenant["id"],
                username=username,
            ).first()
            if u is None:
                u = User(
                    tenant_id=tenant["id"],
                    username=username,
                    email=f"{username}@acme.ug",
                    role_id=role.id,
                    active=True,
                )
                u.set_password(password)
                db.session.add(u)
            else:
                u.active = True
                u.deleted_at = None
                u.role_id = role.id
                u.set_password(password)
            db.session.commit()
            return u.id
        finally:
            clear_tenant()


def _make_member_with_pii(app, tenant):
    """Create an active Member with the fields DSR needs."""
    from app.core.security.crypto import encrypt_sql
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.organization.models import Branch

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(
                    tenant_id=tenant["id"],
                    name="Main",
                    code="MAIN",
                )
                db.session.add(branch)
                db.session.flush()
            m = Member(
                member_no="SOD-0001",
                first_name="Sod",
                last_name="Subject",
                nin_enc=encrypt_sql("CM90012345ABCD"),
                nin_hash="sod-ninhash",
                phone_enc=encrypt_sql("+256700999888"),
                phone_hash="sod-phonehash",
                email="sod@example.com",
                date_of_birth=datetime(1985, 6, 15).date(),
                gender="female",
                branch_id=branch.id,
                status="active",
                joined_at=datetime.now(UTC),
            )
            db.session.add(m)
            db.session.commit()
            return m.id
        finally:
            clear_tenant()


def _get_period(app, tenant_id, *, period_type, start):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            db.session.expire_all()
            return AccountingPeriod.query.filter_by(
                tenant_id=tenant_id,
                period_type=period_type,
                start_date=start,
            ).first()
        finally:
            clear_tenant()


def _get_member(app, tenant_id, mid):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            db.session.expire_all()
            return db.session.get(Member, mid)
        finally:
            clear_tenant()


def _get_latest_dsr(app, tenant_id, mid, kind):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            db.session.expire_all()
            return (
                MemberDsrRequest.query.filter_by(
                    tenant_id=tenant_id,
                    member_id=mid,
                    request_kind=kind,
                )
                .order_by(MemberDsrRequest.id.desc())
                .first()
            )
        finally:
            clear_tenant()


def _approved_events(app, tenant_id, operation):
    """Return sod.critical_path_approved rows for one operation.

    AuditLog.new_value is a JSON-encoded Text column; parse it to filter
    by operation. AuditLog.user_id holds the actor_user_id passed to
    emit_audit_event (the approver for these events).
    """
    import json as _json

    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.audit.models import AuditLog

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            rows = (
                db.session.query(AuditLog)
                .filter_by(
                    action="sod.critical_path_approved",
                    tenant_id=tenant_id,
                )
                .all()
            )
        finally:
            clear_tenant()

    out = []
    for r in rows:
        payload = _json.loads(r.new_value) if r.new_value else {}
        if payload.get("operation") == operation:
            out.append((r, payload))
    return out


# =========================================================================
# Period close
# =========================================================================


def test_period_close_step1_no_approver_rerenders(app, admin_client, tenant):
    resp = admin_client.post(
        "/accounting/periods/close",
        data={"period_type": "month", "year": "2026", "month": "5"},
        follow_redirects=False,
    )
    assert resp.status_code == 200, resp.data[:300]
    assert b"second approver" in resp.data.lower()
    p = _get_period(app, tenant["id"], period_type="month", start=date(2026, 5, 1))
    assert p is None, "period must not be created on step 1"


def test_period_close_step2_valid_approver_creates_period(app, admin_client, tenant, seed_user):
    approver_id = _create_approver(
        app,
        tenant,
        username="pc_approver",
        role_name="accountant",
    )
    resp = admin_client.post(
        "/accounting/periods/close",
        data={
            "period_type": "month",
            "year": "2026",
            "month": "6",
            "approver_username": "pc_approver",
            "approver_password": "test-password-1",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    p = _get_period(app, tenant["id"], period_type="month", start=date(2026, 6, 1))
    assert p is not None, "period must be created on step 2"
    assert p.status == "closed"
    assert p.approved_by_user_id == approver_id, (
        f"approved_by_user_id={p.approved_by_user_id} " f"!= approver_id={approver_id}"
    )

    events = _approved_events(app, tenant["id"], "close_month")
    assert len(events) == 1, f"expected 1 emission, got {len(events)}"
    row, payload = events[0]
    assert payload["approved_by"] == approver_id
    assert payload["initiated_by"] == seed_user["id"]
    assert (
        row.user_id == approver_id
    ), "AuditLog.user_id must map to the approver, not the initiator"


def test_period_close_step2_self_approval_refused(app, admin_client, tenant, seed_user):
    resp = admin_client.post(
        "/accounting/periods/close",
        data={
            "period_type": "month",
            "year": "2026",
            "month": "7",
            "approver_username": seed_user["username"],
            "approver_password": seed_user["password"],
        },
        follow_redirects=False,
    )
    # Self-approval -> re-render with error flash, 200
    assert resp.status_code == 200
    p = _get_period(app, tenant["id"], period_type="month", start=date(2026, 7, 1))
    assert p is None, "period must not be created on self-approval"


def test_period_close_step2_wrong_password_refused(app, admin_client, tenant):
    _create_approver(
        app,
        tenant,
        username="pc_badpw",
        role_name="accountant",
    )
    resp = admin_client.post(
        "/accounting/periods/close",
        data={
            "period_type": "month",
            "year": "2026",
            "month": "8",
            "approver_username": "pc_badpw",
            "approver_password": "wrong-password",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200
    p = _get_period(app, tenant["id"], period_type="month", start=date(2026, 8, 1))
    assert p is None


# =========================================================================
# DSR erase
# =========================================================================


def test_dsr_erase_step1_no_approver_rerenders(app, admin_client, tenant):
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(
        f"/members/{mid}/dsr/erase",
        data={"confirm": "ERASE", "reason": "test reason for erasure"},
        follow_redirects=False,
    )
    assert resp.status_code == 200, resp.data[:300]
    m = _get_member(app, tenant["id"], mid)
    assert m.status == "active", "member must not be erased on step 1"


def test_dsr_erase_step2_valid_approver_erases(app, admin_client, tenant, seed_user):
    approver_id = _create_approver(
        app,
        tenant,
        username="dsr_approver",
        role_name="manager",
    )
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(
        f"/members/{mid}/dsr/erase",
        data={
            "confirm": "ERASE",
            "reason": "test reason for erasure",
            "approver_username": "dsr_approver",
            "approver_password": "test-password-1",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:300]
    m = _get_member(app, tenant["id"], mid)
    assert m.status == "exited"
    assert m.status_reason == "dsr_erasure"
    dsr = _get_latest_dsr(app, tenant["id"], mid, "erase")
    assert dsr is not None
    assert dsr.approved_by_user_id == approver_id

    events = _approved_events(app, tenant["id"], "dsr.erase")
    assert len(events) == 1, f"expected 1 emission, got {len(events)}"
    row, payload = events[0]
    assert payload["approved_by"] == approver_id
    assert payload["initiated_by"] == seed_user["id"]
    assert payload["member_id"] == mid
    assert row.user_id == approver_id, "AuditLog.user_id must map to the approver"


def test_dsr_erase_step2_self_approval_refused(app, admin_client, tenant, seed_user):
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(
        f"/members/{mid}/dsr/erase",
        data={
            "confirm": "ERASE",
            "reason": "test reason for erasure",
            "approver_username": seed_user["username"],
            "approver_password": seed_user["password"],
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200, resp.data[:300]
    m = _get_member(app, tenant["id"], mid)
    assert m.status == "active", "member must not be erased on self-approval"


# =========================================================================
# DSR export
# =========================================================================


def test_dsr_export_get_renders_approver_form(app, admin_client, tenant):
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.get(f"/members/{mid}/dsr/export")
    assert resp.status_code == 200, resp.data[:300]
    assert b"approver_username" in resp.data
    assert b"approver_password" in resp.data


def test_dsr_export_post_no_approver_returns_400(app, admin_client, tenant):
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(f"/members/{mid}/dsr/export", data={})
    assert resp.status_code == 400
    body = resp.get_json()
    assert body is not None
    assert body["error"] == "approval_required"


def test_dsr_export_post_self_approval_returns_400(app, admin_client, tenant, seed_user):
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(
        f"/members/{mid}/dsr/export",
        data={
            "approver_username": seed_user["username"],
            "approver_password": seed_user["password"],
        },
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "self_approval_refused"


def test_dsr_export_post_valid_approver_returns_json(app, admin_client, tenant, seed_user):
    approver_id = _create_approver(
        app,
        tenant,
        username="dsr_exp_approver",
        role_name="manager",
    )
    mid = _make_member_with_pii(app, tenant)
    resp = admin_client.post(
        f"/members/{mid}/dsr/export",
        data={
            "approver_username": "dsr_exp_approver",
            "approver_password": "test-password-1",
        },
    )
    assert resp.status_code == 200, resp.data[:300]
    body = resp.get_json()
    assert "member" in body
    assert body["member"]["member_no"] == "SOD-0001"
    dsr = _get_latest_dsr(app, tenant["id"], mid, "export")
    assert dsr is not None
    assert dsr.approved_by_user_id == approver_id

    events = _approved_events(app, tenant["id"], "dsr.export")
    assert len(events) == 1, f"expected 1 emission, got {len(events)}"
    row, payload = events[0]
    assert payload["approved_by"] == approver_id
    assert payload["initiated_by"] == seed_user["id"]
    assert payload["member_id"] == mid
    assert row.user_id == approver_id, "AuditLog.user_id must map to the approver"
