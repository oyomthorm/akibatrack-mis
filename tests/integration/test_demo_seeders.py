"""Tests for the demo seeders (SACCO + VSLA).

Open item 15. The SACCO demo seeds applications but never approves,
disburses, or repays — so the loan lifecycle UIs (accounts,
repayments, aging, penalty) have nothing to display. The VSLA demo
is rich (proven by test_group_consistency + flask vsla-verify) but
its cycle is still active so no shareout run exists.

Two tests, one guard:
- test_sacco_demo_has_loan_lifecycle: reproducer. RED today (0 loans),
  GREEN after _seed_loan_lifecycle lands.
- test_sacco_demo_trial_balance_still_balanced: guard. Passes today and
  after; ensures enrichment does not break money conservation.

Fixture is FUNCTION-scoped (not module) for the same reason as
test_group_consistency: the autouse _wipe_tenant_tables runs
DELETE FROM members between module fixture setup and test body, which
cascades through loan FKs (loan.member_id → members.id). Function
scope forces wipe-then-seed order.
"""

import uuid

import pytest
from sqlalchemy import func

from app.extensions import db
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)


def _tag():
    return uuid.uuid4().hex[:8]


@pytest.fixture(scope="function")
def seeded_sacco(app):
    """Provision a fresh SACCO tenant and seed via flask seed-demo-sacco.

    uuid-tagged slug; no cleanup (tenants not in the central wipe).
    """
    tag = _tag()
    slug = f"seed-sacco-{tag}"
    email = f"admin@{slug}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="Demo Seeder Test SACCO",
            edition="sacco",
            admin_email=email,
            admin_password="strong-password-1",
        )
        tid = tenant.id

    from app.seeds.sacco import seed_demo_sacco

    try:
        with app.app_context():
            seed_demo_sacco(tenant=slug, members=50, reset=False, seed=42)
    except SystemExit as exc:
        pytest.fail(f"seed-demo-sacco failed: exit={exc.code}")

    yield {"id": tid, "slug": slug}


# ---------------------------------------------------------------------------
# Reproducer — seeder must produce loans in multiple states
# ---------------------------------------------------------------------------


def test_sacco_demo_has_loan_lifecycle(app, seeded_sacco):
    """The seeder must produce at least 2 loans in distinct states.

    Current seeder only creates applications (draft/submitted/withdrawn).
    No approval, disbursement, or repayment occurs, so
    /loans/accounts is empty and /reports/loan-aging shows nothing.

    Expected after Phase 1 seeder enrichment: >= 2 loans, including
    at least one 'active' and at least one 'closed'.
    """
    from app.tenants.loans.models import Loan

    with app.app_context():
        loans = Loan.query.filter_by(tenant_id=seeded_sacco["id"]).all()
        assert len(loans) >= 2, (
            f"REPRODUCER: seeder produced {len(loans)} loans, expected >= 2. "
            f"The seeder creates applications but never approves, disburses, "
            f"or repays. /loans/accounts and /reports/loan-aging are empty."
        )
        statuses = {l.status for l in loans}
        assert "active" in statuses, f"expected at least one 'active' loan, got statuses={statuses}"
        assert "closed" in statuses, f"expected at least one 'closed' loan, got statuses={statuses}"


# ---------------------------------------------------------------------------
# Guard — enrichment must not break the money invariant
# ---------------------------------------------------------------------------


def test_sacco_demo_trial_balance_still_balanced(app, seeded_sacco):
    """Any seeder enrichment must keep total debits == total credits."""
    from app.tenants.accounting.models import JournalLine

    with app.app_context():
        dr = (
            db.session.query(func.coalesce(func.sum(JournalLine.debit), 0))
            .filter(JournalLine.tenant_id == seeded_sacco["id"])
            .scalar()
        )
        cr = (
            db.session.query(func.coalesce(func.sum(JournalLine.credit), 0))
            .filter(JournalLine.tenant_id == seeded_sacco["id"])
            .scalar()
        )
        assert dr == cr, f"trial balance unbalanced after seeder: dr={dr} cr={cr}"


def test_sacco_demo_has_cash_movements(app, seeded_sacco):
    """Open cash session must have movements so close-with-variance is demoable.

    Current seeder opens a cash session with 0 movements. The close flow
    (denomination count -> variance -> approver signature) cannot be
    exercised against an empty session. Expected after Phase 2: >= 1
    movement on the open session.
    """
    from app.tenants.cash.models import CashMovement, CashSession

    with app.app_context():
        sessions = CashSession.query.filter_by(tenant_id=seeded_sacco["id"], status="open").all()
        assert len(sessions) >= 1, f"expected at least one open cash session, got {len(sessions)}"
        total_movements = sum(
            CashMovement.query.filter_by(tenant_id=seeded_sacco["id"], session_id=s.id).count()
            for s in sessions
        )
        assert total_movements >= 1, (
            f"REPRODUCER: seeder produced {total_movements} cash movements "
            f"across {len(sessions)} open sessions, expected >= 1. "
            f"Close-with-variance flow has no data to demonstrate."
        )


def test_sacco_demo_has_bank_statement_import(app, seeded_sacco):
    """At least one bank account has an imported statement, so the
    reconciliation UI has rows to match."""
    from app.tenants.accounting.models import BankAccount
    from app.tenants.bank.models import BankStatementImport

    with app.app_context():
        accounts = BankAccount.query.filter_by(tenant_id=seeded_sacco["id"]).all()
        assert len(accounts) >= 1, f"expected at least one bank account, got {len(accounts)}"
        total_imports = sum(
            BankStatementImport.query.filter_by(
                tenant_id=seeded_sacco["id"], bank_account_id=a.id
            ).count()
            for a in accounts
        )
        assert total_imports >= 1, (
            f"REPRODUCER: seeder produced {total_imports} bank statement "
            f"imports across {len(accounts)} accounts, expected >= 1. "
            f"Bank reconciliation UI has no rows to reconcile."
        )


def test_seed_demo_sacco_topup_no_nin_collision(app):
    """Debt [92-followup-seed-idempotency]: top-up seed must not collide.

    Pre-fix: _create_members started RNG from position 0 on every run, so
    the same --seed produced identical NIN hashes for the top-up members
    as for members 1..N already stored. Second seed raised
    UniqueViolation on uq_members_tenant_nin_hash.

    Post-fix (s48): seed_demo_sacco reseeds RNG as (seed + existing_members)
    on the top-up path (existing > 0) before calling _create_members.
    Fresh seed (existing = 0) is unchanged.

    Reproducer scope: 5 -> 10. About 85% of members get NINs; with 5
    already stored, RNG collision under the pre-fix bug is near-certain
    (P[no collision over 5 draws] = 0.15^5 ~ 7.6e-5).
    """
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )
    from app.tenants.members.models import Member

    tag = _tag()
    slug = f"topup-{tag}"
    email = f"admin@{slug}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="Topup Test SACCO",
            edition="sacco",
            admin_email=email,
            admin_password="strong-password-1",
        )
        tid = tenant.id

    # --- fresh seed: 5 members ---
    from app.seeds.sacco import seed_demo_sacco

    try:
        with app.app_context():
            seed_demo_sacco(tenant=slug, members=5, reset=False, seed=42)
    except SystemExit as exc:
        pytest.fail(f"fresh seed failed: exit={exc.code}")

    with app.app_context():
        n1 = Member.query.filter_by(tenant_id=tid).count()
        assert n1 == 5, f"after fresh seed: expected 5 members, got {n1}"

    # --- top-up: 10 members, NO --reset ---
    # This is the previously-failing path; pre-fix it raised
    # psycopg.errors.UniqueViolation on uq_members_tenant_nin_hash.
    try:
        with app.app_context():
            seed_demo_sacco(tenant=slug, members=10, reset=False, seed=42)
    except SystemExit as exc:
        pytest.fail(f"top-up seed failed: exit={exc.code}")
    # (UniqueViolation guard is subsumed -- if [92-followup] regresses,
    #  psycopg.UniqueViolation propagates from inside the seed and fails
    #  the test directly, before the member count assertion)

    with app.app_context():
        n2 = Member.query.filter_by(tenant_id=tid).count()
        assert n2 == 10, (
            f"after top-up: expected 10 members, got {n2}. " f"({n1} fresh + {n2 - n1} top-up)"
        )
