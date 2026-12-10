"""Permission strings for the cash module (ADR-0027)."""

CASH_SESSION_OPEN = "cash.session.open"
CASH_SESSION_CLOSE = "cash.session.close"
CASH_VARIANCE_OVERRIDE = "cash.variance.override"

CASH_READ = "cash.read"

ALL = (
    CASH_SESSION_OPEN,
    CASH_SESSION_CLOSE,
    CASH_VARIANCE_OVERRIDE,
)


__all__ = [
    "CASH_SESSION_OPEN",
    "CASH_SESSION_CLOSE",
    "CASH_VARIANCE_OVERRIDE",
    "ALL",
    "CASH_READ",
]
