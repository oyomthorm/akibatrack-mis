"""Headline KPI computation for the dashboard (Phase 5.5).

Four scalars, each derived from the module that owns the data:

  total_savings       SUM(SavingsAccount.balance) WHERE status='active'
  loans_outstanding   SUM(balance_principal + interest + penalty - credit)
                      WHERE status IN ('active','in_arrears','suspended')
  cash_on_hand        GL 1000 net debit (ADR-0028: GL is source of truth)
  member_count        COUNT(Member.id) WHERE status='active' AND not deleted

Returns Decimals quantised to 2 places and ints where appropriate.
Empty tenant -> all zeros, never None.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import GLAccount, JournalEntry, JournalLine
from app.tenants.loans.models import Loan
from app.tenants.members.models import Member
from app.tenants.savings.models import SavingsAccount

_TWO_PLACES = Decimal("0.01")

_OUTSTANDING_STATUSES = ("active", "in_arrears", "suspended")


class KpiService:
    """Compute the four dashboard KPIs for the current tenant."""

    @classmethod
    def compute(cls) -> dict:
        tenant_id = get_tenant_id()
        return {
            "total_savings": cls._total_savings(tenant_id),
            "loans_outstanding": cls._loans_outstanding(tenant_id),
            "cash_on_hand": cls._cash_on_hand(tenant_id),
            "member_count": cls._member_count(tenant_id),
        }

    @staticmethod
    def _total_savings(tenant_id: int) -> Decimal:
        total = (
            db.session.query(func.coalesce(func.sum(SavingsAccount.balance), 0))
            .filter(
                SavingsAccount.tenant_id == tenant_id,
                SavingsAccount.status == "active",
                SavingsAccount.deleted_at.is_(None),
            )
            .scalar()
        )
        return Decimal(str(total or 0)).quantize(_TWO_PLACES)

    @staticmethod
    def _loans_outstanding(tenant_id: int) -> Decimal:
        total = (
            db.session.query(
                func.coalesce(
                    func.sum(
                        Loan.balance_principal
                        + Loan.balance_interest
                        + Loan.balance_penalty
                        - Loan.balance_credit
                    ),
                    0,
                )
            )
            .filter(
                Loan.tenant_id == tenant_id,
                Loan.status.in_(_OUTSTANDING_STATUSES),
            )
            .scalar()
        )
        return Decimal(str(total or 0)).quantize(_TWO_PLACES)

    @staticmethod
    def _cash_on_hand(tenant_id: int) -> Decimal:
        total = (
            db.session.query(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .join(GLAccount, GLAccount.id == JournalLine.account_id)
            .filter(
                JournalEntry.tenant_id == tenant_id,
                GLAccount.code == "1000",
            )
            .scalar()
        )
        return Decimal(str(total or 0)).quantize(_TWO_PLACES)

    @staticmethod
    def _member_count(tenant_id: int) -> int:
        return int(
            db.session.query(func.count(Member.id))
            .filter(
                Member.tenant_id == tenant_id,
                Member.status == "active",
                Member.deleted_at.is_(None),
            )
            .scalar()
            or 0
        )
