"""Unit tests for BankAccountService (ADR-0045, Phase 5 Part 5).

The exit criterion (ADR-0045 §D11):
  - two bank accounts, two distinct GL codes, reconcile independently
  - the partial unique index prevents duplicate active accounts
  - reserved codes are rejected; non-asset codes are rejected

Exercises the service in isolation from HTTP. HTTP integration lives
in `tests/integration/test_bank_gl_codes.py`.

Real `users.id` values come from `seed_user`. The service tolerates
`user=None` (audit fields go NULL) but tests pass a stub where the
audit trail matters.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.models import BankAccount, GLAccount
from app.tenants.bank.models import BankReconciliation
from app.tenants.bank.services.bank_account_service import (
    BankAccountError,
    BankAccountService,
)


def _user(seed_user):
    return type("U", (), {"id": seed_user["id"]})()


# ---------------------------------------------------------------------------
# create — happy paths
# ---------------------------------------------------------------------------


def test_create_auto_creates_gl(app, tenant, seed_user):
    """ADR-0045 D4: create-if-absent for a code not in DEFAULT_GL_ACCOUNTS."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            # 1012 is not seeded; service must create it as asset-type.
            assert (
                GLAccount.query.filter_by(
                    tenant_id=tenant["id"],
                    code="1012",
                ).first()
                is None
            )

            account = BankAccountService.create(
                bank_name="Fresh Bank",
                account_number="000012",
                gl_code="1012",
                user=user,
            )
            db.session.commit()

            gl = GLAccount.query.filter_by(
                tenant_id=tenant["id"],
                code="1012",
            ).first()
            assert gl is not None
            assert gl.type == "asset"
            assert gl.name == "Bank - Fresh Bank"
            assert account.gl_account_id == gl.id


def test_create_uses_existing_gl_without_duplicating(app, tenant, seed_user):
    """1010 exists from provisioning; create() must reuse, not duplicate."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            existing = GLAccount.query.filter_by(
                tenant_id=tenant["id"],
                code="1010",
            ).first()
            assert existing is not None
            original_id = existing.id

            account = BankAccountService.create(
                bank_name="Test Bank",
                account_number="000100",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            gls = GLAccount.query.filter_by(
                tenant_id=tenant["id"],
                code="1010",
            ).all()
            assert len(gls) == 1
            assert gls[0].id == original_id
            assert account.gl_account_id == original_id


def test_create_defaults_account_name_to_bank_name(app, tenant, seed_user):
    """R1.2: account_name is required on the table; defaults to bank_name."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Stanbic Current",
                account_number="0100009999",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            assert account.account_name == "Stanbic Current"


def test_create_sets_opening_balance_and_dates(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test Bank",
                account_number="000",
                gl_code="1010",
                opening_balance=Decimal("5000.00"),
                user=user,
            )
            db.session.commit()
            assert account.opening_balance == Decimal("5000.00")
            assert account.current_balance == Decimal("5000.00")
            assert account.opening_balance_date is not None
            assert account.current_balance_date is not None


# ---------------------------------------------------------------------------
# create — error paths
# ---------------------------------------------------------------------------


def test_create_rejects_reserved_code(app, tenant, seed_user):
    """ADR-0045 D1/D8: 1000 is asset-type but reserved for Cash on Hand."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Test",
                    account_number="1",
                    gl_code="1000",
                    user=user,
                )
            assert excinfo.value.code == "invalid_gl_code"


def test_create_rejects_non_asset_gl(app, tenant, seed_user):
    """4010 Fees & Charges is income — cannot back a bank account."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Test",
                    account_number="1",
                    gl_code="4010",
                    user=user,
                )
            assert excinfo.value.code == "invalid_gl_type"


def test_create_rejects_duplicate_active_gl(app, tenant, seed_user):
    """ADR-0045 D3: at most one active account per (tenant, gl_account_id)."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            BankAccountService.create(
                bank_name="First",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Second",
                    account_number="2",
                    gl_code="1010",
                    user=user,
                )
            assert excinfo.value.code == "code_in_use"


def test_create_rejects_placeholder_without_flag(app, tenant, seed_user):
    """D4 step 2: placeholder metadata refused unless force_placeholder."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Bank - Main",
                    account_number="TBD",
                    gl_code="1010",
                    user=user,
                )
            assert excinfo.value.code == "placeholder_value"


def test_create_accepts_placeholder_with_flag(app, tenant, seed_user):
    """CLI break-glass: force_placeholder=True allows the placeholder."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Bank - Main",
                account_number="TBD",
                gl_code="1010",
                force_placeholder=True,
                user=user,
            )
            db.session.commit()
            assert account.bank_name == "Bank - Main"
            assert account.account_number == "TBD"


def test_create_rejects_invalid_account_type(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Test",
                    account_number="1",
                    gl_code="1010",
                    account_type="checking",
                    user=user,
                )
            assert excinfo.value.code == "invalid_account_type"


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------


def test_update_changes_editable_fields(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Original",
                account_number="123",
                gl_code="1012",
                user=user,
            )
            db.session.commit()

            BankAccountService.update(
                account,
                bank_name="Renamed",
                branch_name="Kampala",
                currency="KES",
                user=user,
            )
            db.session.commit()
            assert account.bank_name == "Renamed"
            assert account.branch_name == "Kampala"
            assert account.currency == "KES"


def test_update_rejects_gl_account_id(app, tenant, seed_user):
    """ADR-0045 D9: gl_account_id is immutable."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1012",
                user=user,
            )
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.update(
                    account,
                    gl_account_id=999,
                    user=user,
                )
            assert excinfo.value.code == "gl_account_immutable"


def test_update_rejects_empty_bank_name(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1012",
                user=user,
            )
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.update(account, bank_name="", user=user)
            assert excinfo.value.code == "invalid_bank_name"


# ---------------------------------------------------------------------------
# deactivate
# ---------------------------------------------------------------------------


def test_deactivate_succeeds_without_open_reconciliations(
    app,
    tenant,
    seed_user,
):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            assert account.active is True

            BankAccountService.deactivate(account, user=user)
            db.session.commit()
            assert account.active is False


def test_deactivate_rejects_already_inactive(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            BankAccountService.deactivate(account, user=user)
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.deactivate(account, user=user)
            assert excinfo.value.code == "already_inactive"


def test_deactivate_rejects_open_reconciliation(app, tenant, seed_user):
    """R1.5: status is 'in_progress', not 'draft'."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            rec = BankReconciliation(
                tenant_id=tenant["id"],
                bank_account_id=account.id,
                statement_period_start=date(2026, 1, 1),
                statement_period_end=date(2026, 1, 31),
                statement_closing_balance=Decimal("100.00"),
                gl_closing_balance=Decimal("100.00"),
                difference=Decimal("0.00"),
                status="in_progress",
            )
            db.session.add(rec)
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.deactivate(account, user=user)
            assert excinfo.value.code == "open_draft_reconciliations"


# ---------------------------------------------------------------------------
# reactivate
# ---------------------------------------------------------------------------


def test_reactivate_succeeds(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            BankAccountService.deactivate(account, user=user)
            db.session.commit()
            assert account.active is False

            BankAccountService.reactivate(account, user=user)
            db.session.commit()
            assert account.active is True


def test_reactivate_rejects_already_active(app, tenant, seed_user):
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.reactivate(account, user=user)
            assert excinfo.value.code == "already_active"


def test_reactivate_rejects_conflicting_active_gl(app, tenant, seed_user):
    """D3 + D6: reactivation pre-checks the partial unique index."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            first = BankAccountService.create(
                bank_name="First",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            BankAccountService.deactivate(first, user=user)
            db.session.commit()

            # Second account takes over 1010.
            BankAccountService.create(
                bank_name="Second",
                account_number="2",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            # Reactivating first must be refused.
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.reactivate(first, user=user)
            assert excinfo.value.code == "code_in_use"


def test_reactivate_revalidates_gl_type(app, tenant, seed_user):
    """D8 defence-in-depth: reclassification between deactivate and reactivate."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            account = BankAccountService.create(
                bank_name="Test",
                account_number="1",
                gl_code="1010",
                user=user,
            )
            db.session.commit()
            BankAccountService.deactivate(account, user=user)
            db.session.commit()

            # Reclassify the GL underneath; reactivation must refuse.
            gl = GLAccount.query.filter_by(
                tenant_id=tenant["id"],
                code="1010",
            ).first()
            assert gl is not None
            original_type = gl.type
            try:
                gl.type = "income"
                db.session.commit()

                with pytest.raises(BankAccountError) as excinfo:
                    BankAccountService.reactivate(account, user=user)
                assert excinfo.value.code == "invalid_gl_type"
            finally:
                # Restore 1010's type so subsequent tests see the
                # pristine chart. The shared fixture preserves
                # gl_accounts across tests; leaving 1010 as income
                # would make any later period_close test's P&L net
                # zero (4000 credit canceled by 1010 debit).
                gl.type = original_type
                db.session.commit()
