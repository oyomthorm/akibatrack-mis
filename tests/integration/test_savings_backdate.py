"""Backdated savings transactions (Phase 13.0.6 Phase A, s56).

Verifies deposit()/withdraw() accept posted_at and thread it through to
both the SavingsTransaction.posted_at column and JournalEntry.posting_date
(so business row + GL entry agree on the business date).
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import text


def _seed_account(app, tenant):
    """Create member (via service) + product + savings account."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            if branch is None:
                branch = Branch(tenant_id=tenant["id"], code="MAIN", name="Main", active=True)
                db.session.add(branch)
                db.session.flush()
            member = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Test",
                    "last_name": "User",
                    "phone": f"+2567{uuid.uuid4().hex[:8]}",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "branch_id": branch.id,
                    "status": "active",
                },
            )
            db.session.flush()
            product = SavingsProduct(
                tenant_id=tenant["id"],
                code=f"SAV-{uuid.uuid4().hex[:6]}",
                name="Test Savings",
                interest_method="average_daily_balance",
                interest_rate=Decimal("3.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(product)
            db.session.flush()
            account = SavingsAccount(
                tenant_id=tenant["id"],
                member_id=member.id,
                product_id=product.id,
                account_no=f"ACC-{uuid.uuid4().hex[:8]}",
                balance=Decimal("100000.00"),
                interest_accrued_unposted=Decimal("0.00"),
                last_accrual_date=dt.date.today(),
                status="active",
                opened_at=dt.datetime.now(dt.UTC),
            )
            db.session.add(account)
            db.session.commit()
            return account.id
        finally:
            clear_tenant()


def test_deposit_backdated(app, tenant):
    """deposit(posted_at=D) sets txn.posted_at=D and JE.posting_date=D.date()."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.accounting.models import JournalEntry
    from app.tenants.savings.services.transaction_service import deposit

    account_id = _seed_account(app, tenant)
    when = dt.datetime(2026, 8, 15, 12, 0, tzinfo=dt.UTC)

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            txn = deposit(account_id=account_id, amount="1000.00", actor_id=None, posted_at=when)
            db.session.commit()
            assert txn.posted_at == when
            je = (
                db.session.query(JournalEntry)
                .filter_by(tenant_id=tenant["id"], source_kind="savings.deposit")
                .order_by(JournalEntry.id.desc())
                .first()
            )
            assert je is not None
            assert je.posting_date == dt.date(2026, 8, 15)
        finally:
            clear_tenant()


def test_withdraw_backdated(app, tenant):
    """withdraw(posted_at=D) sets txn.posted_at=D and JE.posting_date=D.date()."""
    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.accounting.models import JournalEntry
    from app.tenants.savings.services.transaction_service import withdraw

    account_id = _seed_account(app, tenant)
    when = dt.datetime(2026, 8, 20, 9, 30, tzinfo=dt.UTC)

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            txn = withdraw(account_id=account_id, amount="500.00", actor_id=None, posted_at=when)
            db.session.commit()
            assert txn.posted_at == when
            je = (
                db.session.query(JournalEntry)
                .filter_by(tenant_id=tenant["id"], source_kind="savings.withdrawal")
                .order_by(JournalEntry.id.desc())
                .first()
            )
            assert je is not None
            assert je.posting_date == dt.date(2026, 8, 20)
        finally:
            clear_tenant()
