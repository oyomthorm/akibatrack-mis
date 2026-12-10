from datetime import datetime, timedelta

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.platform.billing.models import Invoice, Payment
from app.platform.billing.services.invoice_service import InvoiceService
from app.platform.billing.services.momo_billing_service import MomoBillingService
from app.platform.plans.models import Plan
from app.platform.plans.services.plan_service import SubscriptionService
from app.platform.tenants.services.provisioning_service import ProvisioningService


@pytest.fixture
def standard_plan(app, db_session):
    """Ensure a `standard` plan exists for billing tests."""
    plan = Plan.query.filter_by(code="standard").first()
    if plan is None:
        plan = Plan(
            code="standard",
            name="Standard",
            monthly_price=150000,
            currency="UGX",
            max_members=500,
            max_branches=3,
            max_users=20,
            is_public=True,
            sort_order=20,
            active=True,
        )
        db_session.add(plan)
        db_session.commit()
    return plan


def _make_subscription(tenant_id, plan_code="standard"):
    return SubscriptionService.subscribe(tenant_id, plan_code)


def test_invoice_totals_match_lines(app, tenant, db_session, standard_plan):
    with app.app_context(), use_tenant(tenant):
        sub = _make_subscription(tenant["id"])
        start = datetime(2026, 1, 1)
        end = start + timedelta(days=30)
        inv = InvoiceService.generate_for_subscription(sub, start, end)
        assert inv.subtotal == sum(line.amount for line in inv.lines)
        assert inv.total == inv.subtotal + inv.tax


def test_mark_paid_is_idempotent(app, tenant, db_session, standard_plan):
    with app.app_context(), use_tenant(tenant):
        sub = _make_subscription(tenant["id"])
        inv = InvoiceService.generate_for_subscription(
            sub, datetime(2026, 1, 1), datetime(2026, 1, 31)
        )
        InvoiceService.mark_paid(inv, "cash", "REF-1", actor_id=1)
        InvoiceService.mark_paid(inv, "cash", "REF-1", actor_id=1)
        assert inv.status == "paid"
        assert Payment.query.filter_by(invoice_id=inv.id).count() == 1


def test_rls_isolation_between_tenants(app, tenant, db_session, standard_plan):
    """Tenant B cannot see Tenant A's invoices via Postgres RLS."""
    with app.app_context():
        # --- Tenant A: create an invoice under A's RLS context ---
        with use_tenant(tenant):
            sub_a = _make_subscription(tenant["id"])
            inv_a = InvoiceService.generate_for_subscription(
                sub_a, datetime(2026, 1, 1), datetime(2026, 1, 31)
            )
            inv_a_id = inv_a.id

        # --- Second tenant B ---
        tenant_b, _admin_b = ProvisioningService.create(
            slug="billing-isolation-beta",
            name="Billing Isolation Beta SACCO",
            edition="sacco",
            admin_email="admin@billing-isolation-beta.ug",
            admin_password="strong-password-1",
        )
        assert tenant_b.id != tenant["id"]

        # --- Under B's RLS context, A's invoice must be invisible ---
        with use_tenant(tenant_b):
            db_session.expire_all()
            assert db_session.get(Invoice, inv_a_id) is None
            assert InvoiceService.list_for_tenant(tenant_b.id) == []

        # --- Sanity: back under A, the invoice is visible again ---
        with use_tenant(tenant):
            db_session.expire_all()
            assert db_session.get(Invoice, inv_a_id) is not None


def test_momo_callback_marks_paid_once(app, tenant, db_session, standard_plan):
    with app.app_context(), use_tenant(tenant):
        sub = _make_subscription(tenant["id"])
        inv = InvoiceService.generate_for_subscription(
            sub, datetime(2026, 1, 1), datetime(2026, 1, 31)
        )
        payload = MomoBillingService.initiate_payment(inv, "256700000000")
        assert (
            MomoBillingService.handle_callback(
                {"reference": payload["reference"], "status": "SUCCESSFUL"}
            )
            is True
        )
        assert inv.status == "paid"
        assert (
            MomoBillingService.handle_callback(
                {"reference": payload["reference"], "status": "SUCCESSFUL"}
            )
            is True
        )
        assert Payment.query.filter_by(invoice_id=inv.id).count() == 1
