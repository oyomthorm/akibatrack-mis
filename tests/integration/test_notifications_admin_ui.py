"""HTTP tests for notifications admin UI (Phase 7.4c).

Uses seed_user (manager role) which will hold notification.view_log and
notification.manage_opt_in once rbac.py is patched.
"""

import datetime as dt
import uuid
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.notifications.models import (
    NotificationPreference,
    SmsOutbox,
    SmsUsage,
)


def _seed_outbox(tenant_id, status="sent", template_code="fine_applied", n=1):
    ids = []
    for i in range(n):
        row = SmsOutbox(
            tenant_id=tenant_id,
            phone_enc_snapshot=b"\xde\xad\xbe\xef" * 4,
            template_code=template_code,
            context_json={"i": i},
            status=status,
            scheduled_for=dt.datetime.utcnow(),
        )
        db.session.add(row)
        db.session.flush()
        ids.append(row.id)
    db.session.commit()
    return ids


def _login(app, tenant, seed_user):
    app.config["WTF_CSRF_ENABLED"] = False
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={"username": seed_user["username"], "password": seed_user["password"]},
        headers={"Host": host},
    )
    assert resp.status_code in (
        302,
        303,
    ), f"login failed: {resp.status_code} {resp.headers.get('Location')!r}"
    return client, host


def _member_id(app, tenant):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            m = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "NotifTest",
                    "last_name": tag,
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            return m.id


def test_delivery_log_lists_outbox_rows(app, tenant, seed_user):
    with app.app_context():
        with use_tenant(tenant):
            _seed_outbox(tenant["id"], status="sent", n=3)
            _seed_outbox(tenant["id"], status="pending", n=2)
    client, host = _login(app, tenant, seed_user)
    r = client.get("/notifications/log", headers={"Host": host})
    assert r.status_code == 200
    assert b"fine_applied" in r.data
    assert b"Page 1 of" in r.data


def test_delivery_log_filter_by_status(app, tenant, seed_user):
    with app.app_context():
        with use_tenant(tenant):
            _seed_outbox(tenant["id"], status="sent", n=4)
            _seed_outbox(tenant["id"], status="pending", n=2)
    client, host = _login(app, tenant, seed_user)
    r = client.get("/notifications/log?status=pending", headers={"Host": host})
    assert r.status_code == 200
    # Only pending rows in table body; sent should not appear as a badge
    assert r.data.count(b"bg-info text-dark") >= 2


def test_usage_shows_quota_used(app, tenant, seed_user):
    today = dt.date.today()
    period = dt.date(today.year, today.month, 1)
    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                SmsUsage(
                    tenant_id=tenant["id"],
                    period=period,
                    sent_count=17,
                    failed_count=3,
                    cost_ugx=Decimal("600"),
                )
            )
            db.session.commit()
    client, host = _login(app, tenant, seed_user)
    r = client.get("/notifications/usage", headers={"Host": host})
    assert r.status_code == 200
    assert b"20 /" in r.data  # 17 sent + 3 failed
    assert b"600" in r.data


def test_usage_shows_history(app, tenant, seed_user):
    today = dt.date.today()
    with app.app_context():
        with use_tenant(tenant):
            for i in range(3):
                month = today.month - i
                year = today.year
                while month < 1:
                    month += 12
                    year -= 1
                period = dt.date(year, month, 1)
                db.session.add(
                    SmsUsage(
                        tenant_id=tenant["id"],
                        period=period,
                        sent_count=(i + 1) * 10,
                        failed_count=0,
                        cost_ugx=Decimal((i + 1) * 300),
                    )
                )
            db.session.commit()
    client, host = _login(app, tenant, seed_user)
    r = client.get("/notifications/usage", headers={"Host": host})
    assert r.status_code == 200
    assert b"Recent months" in r.data


def test_preferences_get_renders_member_list(app, tenant, seed_user):
    member_id = _member_id(app, tenant)
    client, host = _login(app, tenant, seed_user)
    r = client.get("/notifications/preferences", headers={"Host": host})
    assert r.status_code == 200
    assert b"NotifTest" in r.data
    # Selected member: shows toggles for optional events
    r2 = client.get(
        f"/notifications/preferences?member_id={member_id}",
        headers={"Host": host},
    )
    assert r2.status_code == 200
    assert b"opt_in_meeting_reminder" in r2.data


def test_preferences_post_toggles_opt_in(app, tenant, seed_user):
    member_id = _member_id(app, tenant)
    client, host = _login(app, tenant, seed_user)
    # POST with no opt_in_meeting_reminder -> opt OUT
    r = client.post(
        "/notifications/preferences",
        data={"member_id": str(member_id)},
        headers={"Host": host},
        follow_redirects=True,
    )
    assert r.status_code == 200
    with app.app_context():
        with use_tenant(tenant):
            pref = NotificationPreference.query.filter_by(
                member_id=member_id,
                channel="sms",
                event_code="meeting_reminder",
            ).first()
            assert pref is not None
            assert pref.opted_in is False
