"""Closes [88-seed-moneylender-bank] (s95).

The moneylender seeder now produces a BankAccount at GL 1010 and the
bank lifecycle block imports a statement. Without this, the bank
reconciliation UI has no rows to demonstrate and the cash nav link
leads to an empty page.

Seeds at history_days=0 because the cash+bank lifecycle block only
runs on the fresh-tenant path (see seed_demo_moneylender branch
condition); history_days>0 activates a different cash path.
"""

import uuid

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)


def _provision(app):
    slug = f"ml-seed-{uuid.uuid4().hex[:8]}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name="ML Seeder Test",
            edition="moneylender",
            admin_email=f"admin@{slug}.test",
            admin_password="test-password-1",
        )
        return {"id": t.id, "slug": slug}


def test_moneylender_demo_has_bank_statement_import(app):
    """seed_demo_moneylender produces a BankAccount + import."""
    from app.seeds.moneylender import seed_demo_moneylender
    from app.tenants.accounting.models import BankAccount, GLAccount
    from app.tenants.bank.models import BankStatementImport

    info = _provision(app)
    with app.app_context():
        seed_demo_moneylender(tenant=info["slug"], members=20, seed=42)

    with app.app_context():
        t = db.session.get(Tenant, info["id"])
        with use_tenant(t):
            accounts = BankAccount.query.filter_by(tenant_id=t.id).all()
            assert len(accounts) >= 1, f"expected >=1 bank account, got {len(accounts)}"
            gl_codes = {g.id: g.code for g in GLAccount.query.filter_by(tenant_id=t.id).all()}
            assert all(
                gl_codes.get(a.gl_account_id) == "1010" for a in accounts
            ), "every seeded bank account must point at GL 1010"
            total_imports = sum(
                BankStatementImport.query.filter_by(tenant_id=t.id, bank_account_id=a.id).count()
                for a in accounts
            )
            assert total_imports >= 1, f"expected >=1 bank statement import, got {total_imports}"
