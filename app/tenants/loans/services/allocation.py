"""Pure repayment allocation function (ADR-0033 §D8).

Splits a payment across penalty → interest → principal → credit.
No database, no tenancy, no context. Unit-tested directly in
tests/unit/test_loan_allocation.py.
"""

from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0.00")


def allocate(
    *,
    amount: Decimal,
    balance_penalty: Decimal,
    balance_interest: Decimal,
    balance_principal: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Split `amount` across penalty → interest → principal → credit.

    ADR-0033 §D1 fixes the priority order. §D2 says a partial tier
    payment reduces that tier and stops. §D5 says any excess after
    all three buckets are cleared becomes a credit balance.

    Returns (penalty_paid, interest_paid, principal_paid, credit).
    Invariant: the four values sum to `amount` exactly.
    """
    amount = Decimal(str(amount))
    balance_penalty = Decimal(str(balance_penalty))
    balance_interest = Decimal(str(balance_interest))
    balance_principal = Decimal(str(balance_principal))

    if amount <= 0:
        raise ValueError(f"amount must be positive, got {amount}")

    remaining = amount

    penalty_paid = min(remaining, balance_penalty) if balance_penalty > 0 else ZERO
    remaining -= penalty_paid

    interest_paid = min(remaining, balance_interest) if balance_interest > 0 else ZERO
    remaining -= interest_paid

    principal_paid = min(remaining, balance_principal) if balance_principal > 0 else ZERO
    remaining -= principal_paid

    credit = remaining

    assert penalty_paid + interest_paid + principal_paid + credit == amount, (
        f"allocation invariant violated: "
        f"{penalty_paid} + {interest_paid} + {principal_paid} + {credit} "
        f"!= {amount}"
    )

    return penalty_paid, interest_paid, principal_paid, credit
