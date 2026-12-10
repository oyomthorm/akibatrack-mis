"""Share certificate rendering (ADR-0030).

A certificate is an on-demand view, not a stored row. This module
builds the context a print-CSS template needs; the route renders
it; the member prints it. Nothing is written to the database.

The gating rule is ADR-0026 §D12: a certificate is only issued for
a holding at or above the product's ``minimum_shares``, and only
for a holding greater than zero. Two refusal codes distinguish the
cases — see ADR-0030 §D3.

The reference string (``SHR-{account_id:08d}``) identifies the
account, not the printed page (ADR-0030 §D7).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.shares.models import ShareAccount


class CertificateError(Exception):
    """Raised on refusal. ``code`` is stable and UI-switchable."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Context builder
# ---------------------------------------------------------------------------


def certificate_context(*, account: ShareAccount) -> dict:
    """Build the template context for ``account``'s certificate.

    Raises ``CertificateError`` with code ``no_shares_held`` when the
    account holds zero shares, or ``below_share_minimum`` when the
    holding is positive but below the product's minimum (ADR-0030
    §D3).

    A deactivated product does not refuse (ADR-0030 §D4).

    Reads only; the caller owns the transaction boundary.
    """
    shares = int(account.shares_held or 0)
    if shares <= 0:
        raise CertificateError(
            "no_shares_held",
            "The account holds no shares.",
        )

    product = account.product
    if product is None:
        # Defensive: the FK should prevent this.
        raise CertificateError(
            "product_not_found",
            "The share product could not be loaded.",
        )

    minimum = int(product.minimum_shares or 0)
    if shares < minimum:
        raise CertificateError(
            "below_share_minimum",
            "This holding is below the product's minimum.",
        )

    par_value = Decimal(product.par_value)
    total_value = (par_value * shares).quantize(Decimal("0.01"))

    member = account.member
    member_name = _member_name(member)
    member_number = getattr(member, "member_no", "") or ""

    tenant = db.session.get(Tenant, account.tenant_id)
    tenant_name = getattr(tenant, "name", None) or "SACCO"

    return {
        "reference": f"SHR-{account.id:08d}",
        "tenant_name": tenant_name,
        "member_name": member_name,
        "member_number": member_number,
        "product_name": product.name,
        "product_code": product.code,
        "shares_held": shares,
        "par_value": par_value,
        "total_value": total_value,
        "issued_on": date.today(),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _member_name(member) -> str:
    """Best-effort display name from whatever the Member model exposes."""
    if member is None:
        return "Member"
    first = getattr(member, "first_name", "") or ""
    last = getattr(member, "last_name", "") or ""
    full = f"{first} {last}".strip()
    return full or getattr(member, "member_no", "") or "Member"
