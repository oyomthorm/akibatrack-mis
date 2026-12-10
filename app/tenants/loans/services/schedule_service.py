"""Amortisation engine for loan schedules (ADR-0031).

Supports flat and declining-balance interest across four frequencies
(daily, weekly, monthly, bullet). Uses the largest-remainder allocation
for principal and fee so the sum of installment principals equals the
loan principal exactly — the schedule closes to zero on the final
installment.

Rate convention (ADR-0031 §D2): `monthly_rate_pct` is stored as a
percentage of the monthly rate (`2.000000` = 2% per month). Other
frequencies scale the period rate proportionally to a 30-day month:

    monthly:  period_rate = monthly_rate
    weekly:   period_rate = monthly_rate / 4
    daily:    period_rate = monthly_rate / 30
    bullet:   single installment, interest = monthly_rate × term_months

Bullet's due date lands `term_months` months after `first_due_date`.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

TWO = Decimal("0.01")
ZERO = Decimal("0.00")


@dataclass
class Installment:
    number: int
    due_date: date
    principal: Decimal
    interest: Decimal
    fee: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.principal + self.interest + self.fee


def _q(amount: Decimal) -> Decimal:
    return amount.quantize(TWO, rounding=ROUND_HALF_UP)


def _allocate(total: Decimal, parts: int) -> list[Decimal]:
    """Largest-remainder split of `total` into `parts` cent-precise chunks.

    Guarantees: sum(result) == total, every element is a whole-cent Decimal.
    """
    if parts <= 0:
        raise ValueError("parts must be positive")
    if total < 0:
        raise ValueError("total must be non-negative")
    cents = int((total * 100).to_integral_value(rounding=ROUND_HALF_UP))
    base, rem = divmod(cents, parts)
    return [Decimal(base + (1 if i < rem else 0)) / 100 for i in range(parts)]


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days


def _add_months(start: date, n: int) -> date:
    month = start.month + n
    year = start.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    day = min(start.day, _days_in_month(year, month))
    return date(year, month, day)


def _add_period(start: date, frequency: str, n: int) -> date:
    if frequency == "daily":
        return start + timedelta(days=n)
    if frequency == "weekly":
        return start + timedelta(weeks=n)
    if frequency == "monthly":
        return _add_months(start, n)
    raise ValueError(f"_add_period: unknown frequency {frequency!r}")


def _num_periods(term_months: int, frequency: str) -> int:
    if frequency == "monthly":
        return term_months
    if frequency == "weekly":
        return term_months * 4
    if frequency == "daily":
        return term_months * 30
    if frequency == "bullet":
        return 1
    raise ValueError(f"unknown frequency: {frequency!r}")


def _period_rate(monthly_rate_pct: Decimal, frequency: str) -> Decimal:
    monthly = monthly_rate_pct / Decimal("100")
    if frequency == "monthly":
        return monthly
    if frequency == "weekly":
        return monthly / Decimal("4")
    if frequency == "daily":
        return monthly / Decimal("30")
    if frequency == "bullet":
        return monthly  # not used; _bullet handles it directly
    raise ValueError(f"unknown frequency: {frequency!r}")


def build_schedule(
    principal: Decimal,
    monthly_rate_pct: Decimal,
    term_months: int,
    frequency: str,
    method: str,
    first_due_date: date,
    *,
    fee_total: Decimal = ZERO,
) -> list[Installment]:
    """Return the ordered list of installments for a loan.

    Contract: sum(principal) == principal; sum(fee) == fee_total; final
    installment's principal == residual. This is the exit criterion.
    """
    if principal <= 0:
        raise ValueError("principal must be positive")
    if term_months <= 0:
        raise ValueError("term_months must be positive")
    if method not in ("flat", "declining_balance"):
        raise ValueError(f"unknown interest method: {method!r}")

    if frequency == "bullet":
        installments = _bullet(principal, monthly_rate_pct, term_months, first_due_date)
    else:
        n = _num_periods(term_months, frequency)
        r = _period_rate(monthly_rate_pct, frequency)
        if method == "flat":
            installments = _flat(principal, r, n, frequency, first_due_date)
        else:
            installments = _declining(principal, r, n, frequency, first_due_date)

    if fee_total and fee_total > 0:
        shares = _allocate(fee_total, len(installments))
        for inst, share in zip(installments, shares, strict=False):
            inst.fee = share

    return installments


def _flat(principal, period_rate, n, frequency, first_due_date):
    total_interest = _q(principal * period_rate * Decimal(n))
    principals = _allocate(principal, n)
    interests = _allocate(total_interest, n)
    return [
        Installment(
            number=i + 1,
            due_date=_add_period(first_due_date, frequency, i),
            principal=principals[i],
            interest=interests[i],
        )
        for i in range(n)
    ]


def _declining(principal, period_rate, n, frequency, first_due_date):
    if period_rate == 0:
        principals = _allocate(principal, n)
        return [
            Installment(i + 1, _add_period(first_due_date, frequency, i), principals[i], ZERO)
            for i in range(n)
        ]

    factor = (Decimal(1) + period_rate) ** n
    level_payment = principal * period_rate * factor / (factor - 1)

    installments = []
    outstanding = principal
    for i in range(n):
        interest = _q(outstanding * period_rate)
        if i == n - 1:
            principal_payment = outstanding
        else:
            principal_payment = _q(level_payment - interest)
            if principal_payment < 0:
                principal_payment = ZERO
            if principal_payment > outstanding:
                principal_payment = outstanding
        installments.append(
            Installment(
                number=i + 1,
                due_date=_add_period(first_due_date, frequency, i),
                principal=principal_payment,
                interest=interest,
            )
        )
        outstanding -= principal_payment
    return installments


def _bullet(principal, monthly_rate_pct, term_months, first_due_date):
    interest = _q(principal * (monthly_rate_pct / Decimal("100")) * Decimal(term_months))
    return [Installment(1, _add_months(first_due_date, term_months), principal, interest)]
