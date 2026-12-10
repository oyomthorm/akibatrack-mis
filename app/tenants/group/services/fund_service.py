"""SocialFundService + WelfareFundService — fund movements.

Both funds share the same table (group_fund_transactions) with a
`fund` discriminator. This module provides one internal base and two
thin public classes so call sites read naturally:

    SocialFundService.contribute(...)
    WelfareFundService.disburse(...)

Transactions are append-only. `contribute`, `disburse`, `refund` add
rows; `rollforward` is emitted by ShareoutService.close() at cycle
end, not exposed here.
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..classification import FundKind, FundTransactionKind, GroupError
from ..models import GroupFundTransaction

_TWO = Decimal("0.01")


def _money(x) -> Decimal:
    return Decimal(x).quantize(_TWO, rounding=ROUND_HALF_UP)


class _FundService:
    FUND: str = ""  # set by subclass

    @classmethod
    def _create(
        cls,
        *,
        cycle,
        meeting,
        member,
        kind: str,
        amount,
        reason: str | None = None,
        user=None,
    ) -> GroupFundTransaction:
        amt = _money(amount)
        if amt <= 0:
            raise GroupError(
                "amount_not_positive",
                f"Amount {amt} must be greater than zero.",
            )
        row = GroupFundTransaction(
            tenant_id=get_tenant_id(),
            cycle_id=cycle.id if cycle else None,
            meeting_id=meeting.id if meeting else None,
            fund=cls.FUND,
            kind=kind,
            member_id=member.id if member else None,
            amount=amt,
            reason=reason,
            posted_at=datetime.now(UTC).replace(tzinfo=None),
            posted_by_user_id=getattr(user, "id", None) if user else None,
        )
        db.session.add(row)
        db.session.flush()
        return row

    @classmethod
    def contribute(
        cls,
        *,
        cycle,
        member,
        meeting=None,
        amount,
        reason=None,
        user=None,
    ) -> GroupFundTransaction:
        return cls._create(
            cycle=cycle,
            meeting=meeting,
            member=member,
            kind=FundTransactionKind.CONTRIBUTION.value,
            amount=amount,
            reason=reason,
            user=user,
        )

    @classmethod
    def disburse(
        cls,
        *,
        cycle,
        member=None,
        meeting=None,
        amount,
        reason,
        user,
    ) -> GroupFundTransaction:
        if not reason or not reason.strip():
            raise GroupError("reason_required", "A disbursement reason is required.")
        return cls._create(
            cycle=cycle,
            meeting=meeting,
            member=member,
            kind=FundTransactionKind.DISBURSEMENT.value,
            amount=amount,
            reason=reason.strip(),
            user=user,
        )

    @classmethod
    def refund(
        cls,
        *,
        cycle,
        member,
        meeting=None,
        amount,
        reason=None,
        user=None,
    ) -> GroupFundTransaction:
        return cls._create(
            cycle=cycle,
            meeting=meeting,
            member=member,
            kind=FundTransactionKind.REFUND.value,
            amount=amount,
            reason=reason,
            user=user,
        )

    @classmethod
    def balance(cls, cycle) -> Decimal:
        contrib = (
            db.session.query(db.func.coalesce(db.func.sum(GroupFundTransaction.amount), 0))
            .filter(
                GroupFundTransaction.cycle_id == cycle.id,
                GroupFundTransaction.fund == cls.FUND,
                GroupFundTransaction.kind.in_(
                    (FundTransactionKind.CONTRIBUTION.value, FundTransactionKind.REFUND.value)
                ),
            )
            .scalar()
        )
        out = (
            db.session.query(db.func.coalesce(db.func.sum(GroupFundTransaction.amount), 0))
            .filter(
                GroupFundTransaction.cycle_id == cycle.id,
                GroupFundTransaction.fund == cls.FUND,
                GroupFundTransaction.kind == FundTransactionKind.DISBURSEMENT.value,
            )
            .scalar()
        )
        return _money(_money(contrib) - _money(out))


class SocialFundService(_FundService):
    FUND = FundKind.SOCIAL.value


class WelfareFundService(_FundService):
    FUND = FundKind.WELFARE.value
