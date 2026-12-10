"""Cash backdating tests (Phase 13.0.6 Phase A, s57)."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import text


def _seed_teller(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            role = Role.query.filter_by(name="teller", tenant_id=None).first()
            u = User(
                tenant_id=tenant["id"],
                username=f"teller-{uuid.uuid4().hex[:6]}",
                email=f"teller@{uuid.uuid4().hex[:6]}.test",
                role_id=role.id,
                active=True,
            )
            u.set_password("test-password-1")
            db.session.add(u)
            db.session.commit()
            return u.id
        finally:
            clear_tenant()


def _seed_branch(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.organization.models import Branch

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            b = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if b is None:
                b = Branch(tenant_id=tenant["id"], code="MAIN", name="Main", active=True)
                db.session.add(b)
                db.session.commit()
            return b.id
        finally:
            clear_tenant()


def _naive(x):
    # Normalize to UTC then drop tzinfo: Postgres returns tz-aware
    # values in the session timezone (Africa/Nairobi), so 08:00 UTC
    # reads back as 11:00 EAT. Comparing stripped values would fail
    # even though the instant is identical.
    if x is None:
        return None
    if x.tzinfo is not None:
        x = x.astimezone(dt.UTC).replace(tzinfo=None)
    return x


def test_cash_session_open_backdated(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.cash.services.session_service import open_session

    teller_id = _seed_teller(app, tenant)
    branch_id = _seed_branch(app, tenant)
    when = dt.datetime(2026, 8, 15, 8, 0, tzinfo=dt.UTC)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            s = open_session(
                teller_id=teller_id, branch_id=branch_id, opening_amount="100000.00", opened_at=when
            )
            db.session.commit()
            assert _naive(s.opened_at) == _naive(when), f"opened_at={s.opened_at}"
        finally:
            clear_tenant()


def test_cash_session_close_backdated(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.cash.services.session_service import close_session, open_session

    teller_id = _seed_teller(app, tenant)
    branch_id = _seed_branch(app, tenant)
    open_when = dt.datetime(2026, 8, 15, 8, 0, tzinfo=dt.UTC)
    close_when = dt.datetime(2026, 8, 15, 17, 0, tzinfo=dt.UTC)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            s = open_session(
                teller_id=teller_id,
                branch_id=branch_id,
                opening_amount="100000.00",
                opened_at=open_when,
            )
            db.session.commit()
            s2 = close_session(
                session_id=s.id,
                closing_amount="100000.00",
                closed_at=close_when,
                actor_id=teller_id,
            )
            db.session.commit()
            assert _naive(s2.closed_at) == _naive(close_when), f"closed_at={s2.closed_at}"
            assert s2.variance == Decimal("0.00"), f"variance={s2.variance}"
        finally:
            clear_tenant()


def test_cash_movement_record_in_backdated(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.cash.services.movement_service import record_in
    from app.tenants.cash.services.session_service import open_session

    teller_id = _seed_teller(app, tenant)
    branch_id = _seed_branch(app, tenant)
    move_when = dt.datetime(2026, 8, 15, 10, 0, tzinfo=dt.UTC)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            s = open_session(teller_id=teller_id, branch_id=branch_id, opening_amount="100000.00")
            db.session.commit()
            mv = record_in(
                session_id=s.id, amount="5000.00", actor_id=teller_id, posted_at=move_when
            )
            db.session.commit()
            assert _naive(mv.posted_at) == _naive(move_when), f"posted_at={mv.posted_at}"
        finally:
            clear_tenant()


def test_cash_movement_record_out_backdated(app, tenant):
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.cash.services.movement_service import record_out
    from app.tenants.cash.services.session_service import open_session

    teller_id = _seed_teller(app, tenant)
    branch_id = _seed_branch(app, tenant)
    move_when = dt.datetime(2026, 8, 15, 11, 0, tzinfo=dt.UTC)
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            s = open_session(teller_id=teller_id, branch_id=branch_id, opening_amount="100000.00")
            db.session.commit()
            mv = record_out(
                session_id=s.id, amount="3000.00", actor_id=teller_id, posted_at=move_when
            )
            db.session.commit()
            assert _naive(mv.posted_at) == _naive(move_when), f"posted_at={mv.posted_at}"
        finally:
            clear_tenant()
