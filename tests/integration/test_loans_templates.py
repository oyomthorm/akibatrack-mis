"""HTTP + direct-render coverage for loans/schedule.html and loans/writeoff.html.

Phase 13a [88d] Tier 1 body. Routes: loans/routes.py:688 (schedule),
loans/routes.py:753 (writeoff). Both templates were 0-byte before s68.

Coverage:
  - test_schedule_template_renders: full HTTP path (manager holds loans.read)
  - test_writeoff_template_renders_direct: direct render_template() with
    real Loan + WriteOffForm; proves the template is correct independent
    of the route layer.

The full-HTTP test for writeoff is deferred with debt [112]. See that
debt's body in docs/23_handoff.md section 8 for the s68-B investigation.
The route and template are both correct; the HTTP test is unreliable
because make_disbursed_loan walks HTTP routes internally and leaves
auth state that can clobber the caller's session. Confirmed empirically:
identical code got 200 (XPASS in s68-B-FINAL run) and 403 (s68-B-FINAL2
run) across two consecutive runner invocations.

When [112] lands a deterministic workaround, restore the HTTP test as
`test_writeoff_template_renders` in this file.
"""

from __future__ import annotations

import pytest

from app.core.tenancy.context import tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


def _ensure_user(tenant_model, username, role_name, password):
    with tenant_context(tenant_model):
        existing = User.query.filter_by(
            tenant_id=tenant_model.id,
            username=username,
        ).first()
        if existing is not None:
            existing.set_password(password)
            existing.active = True
            existing.deleted_at = None
            db.session.commit()
            db.session.expunge(existing)
            return existing
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        if role is None:
            role = Role(name=role_name, tenant_id=None)
            db.session.add(role)
            db.session.flush()
        u = User(
            tenant_id=tenant_model.id,
            username=username,
            email=f"{username}@example.test",
            role_id=role.id,
            active=True,
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        db.session.expunge(u)
    return u


def _hosted(app, tenant, username, password):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed for {username}: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            kw.setdefault("follow_redirects", True)
            return self._c.get(*a, **kw)

    return _Hosted(client, host)


def test_schedule_template_renders(app, tenant, tenant_model, make_disbursed_loan):
    _ensure_user(tenant_model, "loans-sched-test", "manager", "pw-12345678")
    loan_id = make_disbursed_loan(principal="100000")
    c = _hosted(app, tenant, "loans-sched-test", "pw-12345678")
    resp = c.get(f"/loans/accounts/{loan_id}/schedule")
    assert resp.status_code == 200, f"schedule: {resp.status_code} body={resp.data[:800]!r}"
    body = resp.data
    assert b"Repayment schedule" in body
    assert b"<table" in body
    assert b"Due date" in body


def test_writeoff_template_renders_direct(app, tenant, make_disbursed_loan):
    from flask import render_template

    from app.core.tenancy.context import set_tenant
    from app.tenants.loans.forms import WriteOffForm
    from app.tenants.loans.models import Loan

    loan_id = make_disbursed_loan(principal="100000")
    with app.test_request_context("/"):
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        loan = db.session.get(Loan, loan_id)
        assert loan is not None
        form = WriteOffForm()
        html = render_template("loans/writeoff.html", loan=loan, form=form)
        assert "Write off loan #" in html
        assert "Write-off is irreversible" in html
        assert 'name="reason"' in html


def test_writeoff_template_renders(app, tenant, tenant_model, make_disbursed_loan):
    """HTTP smoke for /loans/accounts/<id>/write-off (deferred from s68 per [112]).

    Prior to s88 this test was deferred because make_disbursed_loan walked
    HTTP routes internally and left Flask-Login state on the client cookie,
    causing intermittent 403s for otherwise-authorized writes. After the
    s88 refactor the fixture uses direct services; no HTTP is walked inside
    it. Restore the deterministic test now.
    """
    _ensure_user(tenant_model, "loans-wo-test", "tenant_admin", "pw-12345678")
    loan_id = make_disbursed_loan(principal="100000")
    c = _hosted(app, tenant, "loans-wo-test", "pw-12345678")
    resp = c.get(f"/loans/accounts/{loan_id}/write-off")
    assert resp.status_code == 200, f"writeoff: {resp.status_code} body={resp.data[:800]!r}"
    body = resp.data
    assert b"Write off loan #" in body
    assert b"Write-off is irreversible" in body
    assert b'name="reason"' in body
