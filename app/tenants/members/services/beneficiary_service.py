"""Beneficiary CRUD (Phase 2 Part 4).

A member's beneficiaries are the people who receive the member's
estate on death. Their declared shares must total 100% once the
member has any, but the invariant is enforced progressively — see
``validate_does_not_exceed_100`` and ``validate_sums_to_100``.

The share-sum rules are pure functions at the top of this module and
are unit-tested without a database. The service methods that call
them are integration-tested.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from app.extensions import db
from app.tenants.members.models import Beneficiary
from app.tenants.members.services.member_service import (
    _blind_index,
    _encrypt_value,
    _normalize_phone,
)

HUNDRED = Decimal("100.00")


class BeneficiaryError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Pure share-sum validators (unit-tested; see tests/unit)
# ---------------------------------------------------------------------------


def total_shares(shares) -> Decimal:
    """Sum an iterable of share percentages. Empty is zero."""
    return sum(
        (Decimal(str(s)) for s in shares),
        start=Decimal("0.00"),
    )


def validate_does_not_exceed_100(shares) -> None:
    """Refuse if the total exceeds 100.

    Called on every add or update, so a member can be built up
    incrementally without overshooting. A member with zero
    beneficiaries passes vacuously.
    """
    if total_shares(shares) > HUNDRED:
        raise BeneficiaryError("beneficiary_shares_exceed_100")


def validate_sums_to_100(shares) -> None:
    """Refuse if the total is not exactly 100.

    Called by the KYC gate when the tenant requires beneficiaries
    (ADR-0023 §D4). The ``0.00`` case is refused, because a member
    who has no beneficiaries cannot have the invariant satisfied.
    """
    if total_shares(shares) != HUNDRED:
        raise BeneficiaryError("beneficiary_shares_not_100")


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class BeneficiaryService:
    # -- read -----------------------------------------------------------

    @classmethod
    def get(cls, beneficiary_id: int) -> Beneficiary | None:
        return db.session.get(Beneficiary, int(beneficiary_id))

    @classmethod
    def list_for_member(cls, member) -> list[Beneficiary]:
        """Live beneficiaries, in insertion order."""
        return [b for b in member.beneficiaries if b.deleted_at is None]

    @classmethod
    def live_shares(cls, member) -> list[Decimal]:
        return [b.share_percent for b in cls.list_for_member(member)]

    @classmethod
    def total_shares(cls, member) -> Decimal:
        return total_shares(cls.live_shares(member))

    # -- write ----------------------------------------------------------

    @classmethod
    def create(cls, member, data: dict) -> Beneficiary:
        full_name = (data.get("full_name") or "").strip()
        if not full_name:
            raise BeneficiaryError("missing_full_name")
        relationship = (data.get("relationship") or "").strip()
        if not relationship:
            raise BeneficiaryError("missing_relationship")

        share_raw = data.get("share_percent")
        if share_raw is None or str(share_raw).strip() == "":
            raise BeneficiaryError("missing_share")
        try:
            share = Decimal(str(share_raw))
        except Exception as exc:
            raise BeneficiaryError("invalid_share") from exc
        if share <= 0 or share > 100:
            raise BeneficiaryError("invalid_share")

        # Validate the projected total before writing.
        existing = cls.live_shares(member)
        validate_does_not_exceed_100([*existing, share])

        ben = Beneficiary(
            tenant_id=member.tenant_id,
            member_id=member.id,
            full_name=full_name,
            relationship=relationship,
            share_percent=share,
        )
        phone_raw = (data.get("phone") or "").strip()
        if phone_raw:
            phone_norm = _normalize_phone(phone_raw)
            ben.phone_enc = _encrypt_value(phone_norm, member.tenant_id)
            ben.phone_hash = _blind_index(phone_norm, member.tenant_id)

        db.session.add(ben)
        db.session.commit()
        return ben

    @classmethod
    def update(cls, member, ben: Beneficiary, data: dict) -> Beneficiary:
        full_name = (data.get("full_name") or "").strip()
        if not full_name:
            raise BeneficiaryError("missing_full_name")
        relationship = (data.get("relationship") or "").strip()
        if not relationship:
            raise BeneficiaryError("missing_relationship")

        share_raw = data.get("share_percent")
        if share_raw is None or str(share_raw).strip() == "":
            raise BeneficiaryError("missing_share")
        try:
            share = Decimal(str(share_raw))
        except Exception as exc:
            raise BeneficiaryError("invalid_share") from exc
        if share <= 0 or share > 100:
            raise BeneficiaryError("invalid_share")

        # Projected total with this change.
        others = [b.share_percent for b in cls.list_for_member(member) if b.id != ben.id]
        validate_does_not_exceed_100([*others, share])

        ben.full_name = full_name
        ben.relationship = relationship
        ben.share_percent = share

        phone_raw = (data.get("phone") or "").strip()
        if phone_raw:
            phone_norm = _normalize_phone(phone_raw)
            ben.phone_enc = _encrypt_value(phone_norm, member.tenant_id)
            ben.phone_hash = _blind_index(phone_norm, member.tenant_id)
        elif "phone" in data and not phone_raw:
            ben.phone_enc = None
            ben.phone_hash = None

        db.session.add(ben)
        db.session.commit()
        return ben

    @classmethod
    def delete(cls, ben: Beneficiary) -> None:
        ben.deleted_at = datetime.now(UTC)
        db.session.add(ben)
        db.session.commit()

    # -- display --------------------------------------------------------

    @classmethod
    def reveal_phone(cls, ben: Beneficiary) -> str:
        if not ben.phone_enc:
            return ""
        from app.tenants.members.services.member_service import (
            _decrypt_value,
        )

        try:
            return _decrypt_value(ben.phone_enc, ben.tenant_id)
        except Exception:
            return ""

    @classmethod
    def masked_phone(cls, ben: Beneficiary) -> str:
        plain = cls.reveal_phone(ben)
        if not plain:
            return ""
        if len(plain) <= 6:
            return "*" * len(plain)
        return f"{plain[:6]}{'X' * (len(plain) - 9)}{plain[-3:]}"
