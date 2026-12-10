from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")


def to_money(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def sum_money(items) -> Decimal:
    total = ZERO
    for x in items:
        total += to_money(x)
    return total
