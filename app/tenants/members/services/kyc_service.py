"""KYC validation and policy (ADR-0021, ADR-0023 §D4).

Phase 2: L1 format check only. The NIRA existence check (L3) is
reserved by the schema (ADR-0021 §D4) and wired in Phase 8.

`assert_kyc_satisfied` accepts any object exposing the four
attributes it inspects (`nin_enc`, `documents`, `next_of_kin`,
`beneficiaries`). The `Member` model satisfies this; tests may pass
a `SimpleNamespace`.
"""

from __future__ import annotations

import re

NIN_PATTERN = re.compile(r"^(CM|CF)[A-Z0-9]{10}[A-Z0-9]{2}$")


DEFAULT_KYC_POLICY = {
    "nin_required": True,
    "photo_required": True,
    "next_of_kin_required": True,
    "beneficiary_required": False,
}


class KycError(Exception):
    """Raised when KYC policy is not satisfied."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class KycService:
    @classmethod
    def default_policy(cls) -> dict:
        """A fresh copy of the default policy (caller-safe to mutate)."""
        return dict(DEFAULT_KYC_POLICY)

    @classmethod
    def verify_nin(cls, nin: str | None) -> tuple[bool, str | None]:
        """L1 format check. Returns ``(ok, reason)``.

        Pure. No database, no network, no configuration.
        """
        if not nin:
            return False, "nin_missing"
        normalized = nin.strip().upper().replace(" ", "")
        if not NIN_PATTERN.match(normalized):
            return False, "invalid_format"
        return True, None

    @classmethod
    def normalize_nin(cls, nin: str | None) -> str | None:
        if not nin:
            return None
        return nin.strip().upper().replace(" ", "")

    @classmethod
    def assert_kyc_satisfied(cls, member, policy: dict) -> None:
        """Raise ``KycError`` if any required condition is not met.

        ``member`` must expose:

          - ``nin_enc`` — bytes or None
          - ``documents`` — iterable of objects with ``kind`` and
            ``deleted_at``
          - ``next_of_kin`` — iterable of objects with ``deleted_at``
          - ``beneficiaries`` — iterable of objects with
            ``deleted_at`` and ``share_percent``

        The check is order-sensitive: NIN, then photo, then kin,
        then beneficiaries. The first failure raises.
        """
        if policy.get("nin_required") and not member.nin_enc:
            raise KycError("kyc_nin_missing")

        if policy.get("photo_required"):
            has_photo = any(d.kind == "photo" and d.deleted_at is None for d in member.documents)
            if not has_photo:
                raise KycError("kyc_photo_missing")

        if policy.get("next_of_kin_required"):
            has_kin = any(k.deleted_at is None for k in member.next_of_kin)
            if not has_kin:
                raise KycError("kyc_next_of_kin_missing")

        if policy.get("beneficiary_required"):
            live = [b for b in member.beneficiaries if b.deleted_at is None]
            if not live:
                raise KycError("kyc_beneficiary_missing")
            total = sum(b.share_percent for b in live)
            if total != 100:
                raise KycError("kyc_beneficiary_share_sum")

    # ------------------------------------------------------------------
    # Phone (ADR-0006 §Normalization; docs/04 §5.5)
    # ------------------------------------------------------------------

    @classmethod
    def verify_phone(
        cls,
        phone: str | None,
    ) -> tuple[bool, str | None]:
        """Validate a Uganda phone number. Returns ``(ok, reason)``.

        Accepted forms, all normalizing to ``+256XXXXXXXXX`` where
        the 9 national digits start with ``7`` (mobile) or ``3``
        (landline):

            0772123456
            772123456
            256772123456
            +256772123456
            +256 772 123 456
            +256-772-123-456

        Pure. No database, no network, no configuration.
        """
        if not phone:
            return False, "phone_missing"

        digits = "".join(c for c in phone if c.isdigit())
        if not digits:
            return False, "phone_no_digits"

        if digits.startswith("256"):
            national = digits[3:]
        elif digits.startswith("0"):
            national = digits[1:]
        else:
            national = digits

        if len(national) != 9:
            return False, "phone_wrong_length"
        if national[0] not in ("7", "3", "4"):
            return False, "phone_invalid_prefix"
        return True, None

    @classmethod
    def normalize_phone(cls, phone: str | None) -> str:
        """Return the canonical ``+256XXXXXXXXX`` form.

        Raises ``KycError('phone_invalid')`` on any input that
        ``verify_phone`` rejects.
        """
        ok, reason = cls.verify_phone(phone)
        if not ok:
            raise KycError("phone_invalid", reason or "")

        digits = "".join(c for c in (phone or "") if c.isdigit())
        if digits.startswith("256"):
            return f"+{digits}"
        if digits.startswith("0"):
            return f"+256{digits[1:]}"
        return f"+256{digits}"
