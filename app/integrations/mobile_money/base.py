"""Mobile money provider interface.

Implementations land in Phase 7 (MTN MoMo, Airtel Money). No
implementation exists yet; the interface exists so that Phase 7
has a target to build against and does not invent its own shape.

See ADR-0039 D6-D8.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class PaymentRequest:
    """The result of asking a provider to collect a payment.

    `reference` is the caller's idempotency key; the caller
    supplies it and the provider echoes it back.
    `provider_reference` is the provider's own identifier, needed
    for status lookups and support conversations.
    """

    reference: str
    provider_reference: str
    status: str  # "pending" | "accepted" | "rejected"


@dataclass(frozen=True)
class CallbackResult:
    """The parsed form of a provider callback."""

    reference: str
    status: str  # "succeeded" | "failed" | "pending"
    amount: Decimal | None = None


@dataclass(frozen=True)
class PaymentStatus:
    """The result of polling a provider for a payment's status."""

    reference: str
    status: str  # "pending" | "succeeded" | "failed"
    amount: Decimal | None = None


class MobileMoneyProvider(ABC):
    """A provider of mobile money collections and payouts.

    Post-GA (roadmap v1.1) will provide `MTNMoMoProvider` and
    `AirtelMoneyProvider`. A provider instance is expected to be
    stateless and reusable; per-tenant credentials are supplied at
    construction time by the caller.
    """

    @abstractmethod
    def initiate_payment(
        self,
        *,
        phone: str,
        amount: Decimal,
        reference: str,
    ) -> PaymentRequest:
        """Ask the provider to collect `amount` from `phone`.

        Idempotent on `reference`: a second call with the same
        reference returns the same `PaymentRequest` and does not
        create a second collection at the provider.
        """

    @abstractmethod
    def handle_callback(self, payload: dict) -> CallbackResult:
        """Parse a provider callback into a `CallbackResult`.

        Raises `ValueError` on a payload the provider's schema
        cannot accommodate. The caller is responsible for
        signature verification; this method only parses.
        """

    @abstractmethod
    def check_status(self, reference: str) -> PaymentStatus:
        """Poll the provider for the current status of a payment."""

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"
