"""Next of kin CRUD (Phase 2 Part 4).

A next of kin is an emergency contact. They do not receive money on
the member's death; that is a beneficiary's role. At most one next
of kin per member may be marked ``is_primary``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.extensions import db
from app.tenants.members.models import NextOfKin
from app.tenants.members.services.member_service import (
    _blind_index,
    _decrypt_value,
    _encrypt_value,
    _normalize_phone,
)


class KinError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class NextOfKinService:
    # -- read -----------------------------------------------------------

    @classmethod
    def get(cls, kin_id: int) -> NextOfKin | None:
        return db.session.get(NextOfKin, int(kin_id))

    @classmethod
    def list_for_member(cls, member) -> list[NextOfKin]:
        return [k for k in member.next_of_kin if k.deleted_at is None]

    @classmethod
    def primary_for_member(cls, member) -> NextOfKin | None:
        for k in cls.list_for_member(member):
            if k.is_primary:
                return k
        return None

    # -- write ----------------------------------------------------------

    @classmethod
    def create(cls, member, data: dict) -> NextOfKin:
        full_name = (data.get("full_name") or "").strip()
        if not full_name:
            raise KinError("missing_full_name")
        relationship = (data.get("relationship") or "").strip()
        if not relationship:
            raise KinError("missing_relationship")

        make_primary = bool(data.get("is_primary"))

        kin = NextOfKin(
            tenant_id=member.tenant_id,
            member_id=member.id,
            full_name=full_name,
            relationship=relationship,
            address=(data.get("address") or "").strip() or None,
            is_primary=make_primary,
        )

        phone_raw = (data.get("phone") or "").strip()
        if phone_raw:
            phone_norm = _normalize_phone(phone_raw)
            kin.phone_enc = _encrypt_value(phone_norm, member.tenant_id)
            kin.phone_hash = _blind_index(phone_norm, member.tenant_id)

        # Demote any existing primary before adding a new one.
        if make_primary:
            for other in cls.list_for_member(member):
                if other.is_primary:
                    other.is_primary = False
                    db.session.add(other)

        db.session.add(kin)
        db.session.commit()
        return kin

    @classmethod
    def update(cls, member, kin: NextOfKin, data: dict) -> NextOfKin:
        full_name = (data.get("full_name") or "").strip()
        if not full_name:
            raise KinError("missing_full_name")
        relationship = (data.get("relationship") or "").strip()
        if not relationship:
            raise KinError("missing_relationship")

        kin.full_name = full_name
        kin.relationship = relationship
        kin.address = (data.get("address") or "").strip() or None

        phone_raw = (data.get("phone") or "").strip()
        if phone_raw:
            phone_norm = _normalize_phone(phone_raw)
            kin.phone_enc = _encrypt_value(phone_norm, member.tenant_id)
            kin.phone_hash = _blind_index(phone_norm, member.tenant_id)
        elif "phone" in data and not phone_raw:
            kin.phone_enc = None
            kin.phone_hash = None

        make_primary = bool(data.get("is_primary"))
        if make_primary and not kin.is_primary:
            for other in cls.list_for_member(member):
                if other.id != kin.id and other.is_primary:
                    other.is_primary = False
                    db.session.add(other)
        kin.is_primary = make_primary

        db.session.add(kin)
        db.session.commit()
        return kin

    @classmethod
    def delete(cls, kin: NextOfKin) -> None:
        kin.deleted_at = datetime.now(UTC)
        db.session.add(kin)
        db.session.commit()

    # -- display --------------------------------------------------------

    @classmethod
    def reveal_phone(cls, kin: NextOfKin) -> str:
        if not kin.phone_enc:
            return ""
        try:
            return _decrypt_value(kin.phone_enc, kin.tenant_id)
        except Exception:
            return ""

    @classmethod
    def masked_phone(cls, kin: NextOfKin) -> str:
        plain = cls.reveal_phone(kin)
        if not plain:
            return ""
        if len(plain) <= 6:
            return "*" * len(plain)
        return f"{plain[:6]}{'X' * (len(plain) - 9)}{plain[-3:]}"
