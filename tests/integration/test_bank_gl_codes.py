"""Integration exit criterion for ADR-0045 Part 5 (§D11 + R1.15).

Service-level. §D11's HTTP step is covered separately once Part 5's
`/bank/accounts/*` routes land; the ADR's balance-sheet step is
deliberately not asserted here (R1.15: BALANCE_SHEET_SECTIONS is a
hardcoded constant, not dynamic over `bank_accounts`).

Asserts:
  - two accounts at distinct GL codes reconcile independently
  - each `gl_closing_balance` reflects its own journal activity,
    not the pool (100k vs 50k, not 150k)
  - R1.15: each `current_balance` cache matches its own close
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.models import BankAccount
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.bank.services import importer_service, reconciliation_service
from app.tenants.bank.services.bank_account_service import (
    BankAccountError,
    BankAccountService,
)


def _user(seed_user):
    return type("U", (), {"id": seed_user["id"]})()


def _csv_single_deposit(credit: Decimal) -> bytes:
    """One statement row: deposit of `credit`, implied opening 0."""
    buf = io.StringIO()
    buf.write("Date,Description,Reference,Debit,Credit,Balance\n")
    buf.write(f"2026-03-15,Deposit,R1,0.00,{credit:.2f},{credit:.2f}\n")
    return buf.getvalue().encode("utf-8")


def test_two_bank_accounts_reconcile_independently(app, tenant, seed_user):
    """§D11 exit criterion + R1.15 current_balance wiring."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            acct_a = BankAccountService.create(
                bank_name="Stanbic Current",
                account_number="0100001234567",
                gl_code="1010",
                user=user,
            )
            acct_b = BankAccountService.create(
                bank_name="Centenary Savings",
                account_number="3100009876543",
                gl_code="1011",
                user=user,
            )
            db.session.commit()
            a_id, b_id = acct_a.id, acct_b.id

            GLService.post(
                source_kind="test.deposit",
                source_id=None,
                posting_date=date(2026, 3, 15),
                lines=[
                    {"code": "1010", "debit": Decimal("100000.00"), "credit": Decimal("0")},
                    {"code": "4000", "debit": Decimal("0"), "credit": Decimal("100000.00")},
                ],
                tenant_id=tenant["id"],
            )
            GLService.post(
                source_kind="test.deposit",
                source_id=None,
                posting_date=date(2026, 3, 15),
                lines=[
                    {"code": "1011", "debit": Decimal("50000.00"), "credit": Decimal("0")},
                    {"code": "4000", "debit": Decimal("0"), "credit": Decimal("50000.00")},
                ],
                tenant_id=tenant["id"],
            )
            db.session.commit()

            imp_a = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=a_id,
                filename="stanbic_2026_03.csv",
                content_bytes=_csv_single_deposit(Decimal("100000.00")),
            )
            imp_b = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=b_id,
                filename="centenary_2026_03.csv",
                content_bytes=_csv_single_deposit(Decimal("50000.00")),
            )
            db.session.commit()

            reconciliation_service.auto_match(tenant["id"], imp_a.id)
            reconciliation_service.auto_match(tenant["id"], imp_b.id)
            db.session.commit()

            rec_a = reconciliation_service.finalise(
                tenant["id"],
                imp_a.id,
                actor_id=user.id,
            )
            rec_b = reconciliation_service.finalise(
                tenant["id"],
                imp_b.id,
                actor_id=user.id,
            )
            db.session.commit()

            acct_a_db = db.session.get(BankAccount, a_id)
            acct_b_db = db.session.get(BankAccount, b_id)

            assert rec_a.gl_closing_balance == Decimal("100000.00")
            assert rec_b.gl_closing_balance == Decimal("50000.00")

            # R1.15: current_balance cache reflects each own close
            assert acct_a_db.current_balance == Decimal("100000.00")
            assert acct_b_db.current_balance == Decimal("50000.00")

            # Not pooled
            assert rec_a.gl_closing_balance != Decimal("150000.00")
            assert rec_b.gl_closing_balance != Decimal("150000.00")
            assert acct_a_db.current_balance != acct_b_db.current_balance


def test_duplicate_gl_code_rejected(app, tenant, seed_user):
    """§D3: at most one active account per (tenant, gl_account_id)."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            BankAccountService.create(
                bank_name="First Bank",
                account_number="111",
                gl_code="1010",
                user=user,
            )
            db.session.commit()

            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Second Bank",
                    account_number="222",
                    gl_code="1010",
                    user=user,
                )
            assert excinfo.value.code == "code_in_use"


def test_protected_gl_code_rejected(app, tenant, seed_user):
    """§D1/§D8: 1000 Cash on Hand is asset-type but reserved."""
    user = _user(seed_user)
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankAccountError) as excinfo:
                BankAccountService.create(
                    bank_name="Cash Drawer",
                    account_number="000",
                    gl_code="1000",
                    user=user,
                )
            assert excinfo.value.code == "invalid_gl_code"
