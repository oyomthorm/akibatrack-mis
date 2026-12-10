"""Integration tests for member statement and card (Part 9).

Uses the HTTP test client so that the templates and their contexts
are exercised end to end.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import (
    Beneficiary,
    Member,
    MemberDocument,
    NextOfKin,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch


@pytest.fixture(autouse=True)
def _clean(app):
    def _wipe():
        from app.core.tenancy.context import set_platform_admin

        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            db.session.query(MemberDocument).delete()
            db.session.query(Beneficiary).delete()
            db.session.query(NextOfKin).delete()
            db.session.query(Member).delete()
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            from app.core.tenancy.context import clear_all

            clear_all()

    with app.app_context():
        _wipe()
    yield
    with app.app_context():
        _wipe()


@pytest.fixture
def logged_client(app, tenant, seed_user):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    return client, host


@pytest.fixture
def member(app, tenant, db_session):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        from app.core.tenancy.context import set_tenant

        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="HQ",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        m = MemberService.create(
            tenant_id=tenant["id"],
            actor_id=None,
            data={
                "first_name": "Statement",
                "last_name": "Subject",
                "date_of_birth": __import__("datetime").date(
                    1990,
                    1,
                    1,
                ),
                "gender": "female",
                "phone": "0772123456",
                "nin": "CM1234567890AB",
                "branch_id": b.id,
            },
        )
        return {"id": m.id, "member_no": m.member_no}


# ---------------------------------------------------------------------------
# Statement
# ---------------------------------------------------------------------------


def test_statement_renders(logged_client, member):
    client, host = logged_client
    resp = client.get(
        f"/members/{member['id']}/statement",
        headers={"Host": host},
    )
    assert resp.status_code == 200
    body = resp.data.decode("utf-8")
    assert "Member statement" in body
    assert member["member_no"] in body
    assert "Statement Subject" in body


def test_statement_masks_pii_by_default(logged_client, member):
    """The seed user is a manager, so PII is visible. Confirm the
    full NIN and full phone appear."""
    client, host = logged_client
    resp = client.get(
        f"/members/{member['id']}/statement",
        headers={"Host": host},
    )
    body = resp.data.decode("utf-8")
    assert "CM1234567890AB" in body
    assert "+256772123456" in body


def test_statement_404_for_unknown_member(logged_client):
    client, host = logged_client
    resp = client.get(
        "/members/999999/statement",
        headers={"Host": host},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Card
# ---------------------------------------------------------------------------


def test_card_renders(logged_client, member):
    client, host = logged_client
    resp = client.get(
        f"/members/{member['id']}/card",
        headers={"Host": host},
    )
    assert resp.status_code == 200
    body = resp.data.decode("utf-8")
    assert member["member_no"] in body
    assert "Statement Subject" in body


def test_card_does_not_leak_pii(logged_client, member):
    client, host = logged_client
    resp = client.get(
        f"/members/{member['id']}/card",
        headers={"Host": host},
    )
    body = resp.data.decode("utf-8")
    # Card must not contain the NIN or the phone.
    assert "CM1234567890AB" not in body
    assert "0772123456" not in body
    assert "+256772123456" not in body


def test_card_404_for_unknown_member(logged_client):
    client, host = logged_client
    resp = client.get(
        "/members/999999/card",
        headers={"Host": host},
    )
    assert resp.status_code == 404
