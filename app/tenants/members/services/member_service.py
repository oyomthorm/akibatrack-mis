"""Member CRUD (Phase 2 Part 2).

The status workflow is defined in ADR-0023 and is fully wired in
Part 3. Part 2 provides the CRUD half: create, update, read, list.

Encryption
----------
Per ADR-0006, NIN and phone are stored as pgcrypto ciphertext in
``nin_enc`` / ``phone_enc`` and as HMAC-SHA256 blind indexes in
``nin_hash`` / ``phone_hash``. The per-tenant key is derived from
``ENCRYPTION_KEY`` (config) and ``tenant_id``.

These helpers live here for Part 2. Part 3 moves them to
``app/core/security/crypto.py`` when the KYC service is filled in.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime

from flask import current_app
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.platform.tenants.models import TenantConfig
from app.tenants.members.models import Member
from app.tenants.members.services.kyc_service import (
    KycService,
)
from app.tenants.members.services.member_number_service import (
    MemberNumberError,
    MemberNumberService,
)


class MemberError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Crypto helpers (Part 2; moved to crypto.py in Part 3)
# ---------------------------------------------------------------------------


def _master_key() -> str:
    key = current_app.config.get("ENCRYPTION_KEY")
    if not key:
        raise MemberError(
            "encryption_key_missing",
            "ENCRYPTION_KEY is not configured.",
        )
    return key


def _tenant_key(tenant_id: int) -> str:
    """Per-tenant key. Hex digest, used directly as a pgcrypto key."""
    return hmac.new(
        _master_key().encode(),
        f"tenant:{int(tenant_id)}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _encrypt_value(plaintext: str, tenant_id: int) -> bytes:
    """Encrypt via pgcrypto. Returns ciphertext bytes."""
    key = _tenant_key(tenant_id)
    result = db.session.execute(
        text("SELECT pgp_sym_encrypt(:v, :k)"),
        {"v": plaintext, "k": key},
    ).scalar()
    return result


def _decrypt_value(ciphertext: bytes, tenant_id: int) -> str:
    """Decrypt via pgcrypto. Returns plaintext."""
    if not ciphertext:
        return ""
    key = _tenant_key(tenant_id)
    result = db.session.execute(
        text("SELECT pgp_sym_decrypt(:c, :k)"),
        {"c": ciphertext, "k": key},
    ).scalar()
    return result


def _blind_index(value: str, tenant_id: int) -> str:
    """HMAC-SHA256 of the normalized value, keyed per tenant."""
    normalized = value.strip().upper().replace(" ", "")
    key = _tenant_key(tenant_id).encode()
    return hmac.new(
        key,
        normalized.encode(),
        hashlib.sha256,
    ).hexdigest()


def _normalize_phone(phone: str) -> str:
    """Canonical Ugandan phone: +2567XXXXXXXX or +2563XXXXXXXX.

    Non-Ugandan prefixes are left in a best-effort form; format
    validation is a Part 3 concern.
    """
    digits = "".join(c for c in phone if c.isdigit())
    if digits.startswith("256") and len(digits) >= 12:
        return f"+{digits}"
    if digits.startswith("0") and len(digits) == 10:
        return f"+256{digits[1:]}"
    if len(digits) == 9:
        return f"+256{digits}"
    return f"+{digits}" if digits else phone


# ---------------------------------------------------------------------------
# MemberService
# ---------------------------------------------------------------------------


class MemberService:
    # -- read -----------------------------------------------------------

    @classmethod
    def get(cls, member_id: int) -> Member | None:
        return db.session.get(Member, int(member_id))

    @classmethod
    def list_for_tenant(
        cls,
        *,
        status: str | None = None,
        query: str | None = None,
        page: int = 1,
        per_page: int = 25,
    ) -> tuple[list[Member], int]:
        """Return ``(rows, total)`` for the current tenant.

        Delegates to :class:`SearchService` so that ``query`` may be
        a name, a NIN, a phone, or a member number. RLS scopes the
        query automatically.
        """
        from app.tenants.members.services.search_service import (
            SearchService,
        )

        rows, total, _field = SearchService.search(
            q=query,
            status=status,
            page=page,
            per_page=per_page,
        )
        return rows, total

    # -- write ----------------------------------------------------------

    @classmethod
    def create(
        cls,
        tenant_id: int,
        actor_id: int | None,
        data: dict,
    ) -> Member:
        """Create a Member.

        Retries up to three times on a ``member_no`` collision
        (ADR-0020 §D5).
        """
        first_name = (data.get("first_name") or "").strip()
        last_name = (data.get("last_name") or "").strip()
        if not first_name or not last_name:
            raise MemberError("missing_name")

        phone_raw = (data.get("phone") or "").strip()
        if not phone_raw:
            raise MemberError("missing_phone")
        phone_norm = _normalize_phone(phone_raw)

        nin_raw = (data.get("nin") or "").strip() or None

        if nin_raw:
            nin_hash = _blind_index(nin_raw, tenant_id)
            existing = Member.query.filter(Member.nin_hash == nin_hash).first()
            if existing is not None:
                raise MemberError(
                    "duplicate_nin",
                    f"NIN already used by member {existing.member_no}.",
                )

        joined_at = data.get("joined_at") or datetime.now(UTC)

        last_error: Exception | None = None
        for _attempt in range(3):
            try:
                member_no = MemberNumberService.next(tenant_id)
                member = Member(
                    tenant_id=tenant_id,
                    member_no=member_no,
                    first_name=first_name,
                    middle_name=(data.get("middle_name") or "").strip() or None,
                    last_name=last_name,
                    date_of_birth=data.get("date_of_birth"),
                    gender=data.get("gender") or "undisclosed",
                    email=(data.get("email") or "").strip() or None,
                    address=(data.get("address") or "").strip() or None,
                    branch_id=int(data["branch_id"]),
                    status=data.get("status") or "draft",
                    joined_at=joined_at,
                )
                member.phone_enc = _encrypt_value(phone_norm, tenant_id)
                member.phone_hash = _blind_index(phone_norm, tenant_id)
                if nin_raw:
                    member.nin_enc = _encrypt_value(nin_raw, tenant_id)
                    member.nin_hash = _blind_index(nin_raw, tenant_id)

                db.session.add(member)
                db.session.flush()
                db.session.commit()
                return member
            except IntegrityError as exc:
                db.session.rollback()
                last_error = exc
                continue
            except MemberNumberError as exc:
                raise MemberError(
                    "numbering_exhausted",
                    str(exc),
                ) from exc

        raise MemberError(
            "numbering_conflict",
            "Could not allocate a member number after 3 attempts.",
        ) from last_error

    @classmethod
    def update(
        cls,
        member: Member,
        data: dict,
        actor_id: int | None = None,
    ) -> Member:
        """Update the editable fields.

        ``member_no``, ``tenant_id``, ``status``, and the encrypted
        columns are not editable through this method.
        """
        first_name = (data.get("first_name") or "").strip()
        last_name = (data.get("last_name") or "").strip()
        if not first_name or not last_name:
            raise MemberError("missing_name")

        member.first_name = first_name
        member.middle_name = (data.get("middle_name") or "").strip() or None
        member.last_name = last_name
        if data.get("date_of_birth"):
            member.date_of_birth = data["date_of_birth"]
        if data.get("gender"):
            member.gender = data["gender"]
        member.email = (data.get("email") or "").strip() or None
        member.address = (data.get("address") or "").strip() or None

        db.session.add(member)
        db.session.flush()
        db.session.commit()
        return member

    # -- PII display ----------------------------------------------------

    @classmethod
    def reveal_nin(cls, member: Member) -> str | None:
        if not member.nin_enc:
            return None
        try:
            return _decrypt_value(member.nin_enc, member.tenant_id)
        except Exception:
            return None

    @classmethod
    def reveal_phone(cls, member: Member) -> str:
        if not member.phone_enc:
            return ""
        try:
            return _decrypt_value(member.phone_enc, member.tenant_id)
        except Exception:
            return ""

    @classmethod
    def masked_nin(cls, member: Member) -> str | None:
        plain = cls.reveal_nin(member)
        if not plain:
            return None
        if len(plain) <= 5:
            return "*" * len(plain)
        return f"{plain[:2]}{'X' * (len(plain) - 5)}{plain[-3:]}"

    @classmethod
    def masked_phone(cls, member: Member) -> str:
        plain = cls.reveal_phone(member)
        if not plain:
            return ""
        if len(plain) <= 6:
            return "*" * len(plain)
        return f"{plain[:6]}{'X' * (len(plain) - 9)}{plain[-3:]}"

    # -- status workflow (Part 3 fills in) ------------------------------

    ALLOWED_TRANSITIONS = {
        "draft": {"pending_kyc", "active", "deceased"},
        "pending_kyc": {"active", "draft", "deceased"},
        "active": {"suspended", "exited", "deceased"},
        "suspended": {"active", "exited", "deceased"},
        "exited": {"active", "deceased"},
        "deceased": set(),
    }

    REASON_REQUIRED = {
        ("pending_kyc", "draft"),
        ("active", "suspended"),
        ("active", "exited"),
        ("suspended", "active"),
        ("suspended", "exited"),
        ("exited", "active"),
    }

    @classmethod
    def assert_transition(cls, from_status: str, to_status: str) -> None:
        if from_status == to_status:
            raise MemberError("no_op_transition")
        allowed = cls.ALLOWED_TRANSITIONS.get(from_status, set())
        if to_status not in allowed:
            raise MemberError(f"transition_not_allowed:{from_status}->{to_status}")

    @classmethod
    def transition(
        cls,
        member: Member,
        to_status: str,
        reason: str | None = None,
        actor_id: int | None = None,
    ) -> None:
        raise NotImplementedError("Phase 2 Part 3")

    # -- state machine helpers ------------------------------------------

    @classmethod
    def allowed_from(cls, from_status: str) -> set[str]:
        """Target statuses reachable from ``from_status``."""
        return set(cls.ALLOWED_TRANSITIONS.get(from_status, ()))

    @classmethod
    def policy_for_tenant(cls, tenant_id: int) -> dict:
        """Read the tenant's KYC policy, merged with defaults.

        The tenant's overrides live in
        ``TenantConfig.settings['kyc_requirements']``. A missing
        config or a missing key falls back to the default policy
        (ADR-0023 §D4).
        """
        config = (
            db.session.query(TenantConfig)
            .filter(TenantConfig.tenant_id == int(tenant_id))
            .one_or_none()
        )
        settings = (config.settings if config else None) or {}
        overrides = settings.get("kyc_requirements") or {}
        policy = KycService.default_policy()
        policy.update(overrides)
        return policy

    @staticmethod
    def _emit_signal(member, event: str, actor_id: int | None) -> None:
        """Emit a ``member.<event>`` signal, if one is declared.

        No subscribers exist in Phase 2. This is a placeholder so
        that Phase 4 (loans) and Phase 7 (notifications) can hook
        in without a code change here. It never raises.
        """
        try:
            from app import signals as _signals
        except Exception:
            return

        sig = None
        ns = getattr(_signals, "member", None)
        if ns is not None:
            sig = getattr(ns, event, None)
        if sig is None:
            sig = getattr(_signals, f"member_{event}", None)
        if sig is None:
            return

        try:
            sig.send(
                member.__class__,
                member_id=member.id,
                tenant_id=member.tenant_id,
                actor_id=actor_id,
            )
        except Exception:
            # Never let a signal failure break the transition.
            pass

    # -- status transition ---------------------------------------------

    @classmethod
    def transition(
        cls,
        member,
        to_status: str,
        reason: str | None = None,
        actor_id: int | None = None,
    ) -> None:
        """Apply a status transition (ADR-0023).

        Raises ``MemberError`` for an illegal transition or a missing
        reason; raises ``KycError`` if the transition to ``active``
        does not satisfy the tenant's KYC policy.

        On success: writes ``member.status`` and ``member.status_reason``,
        commits, and emits the corresponding signal.
        """
        cls.assert_transition(member.status, to_status)

        # Reason gate
        needs_reason = to_status == "deceased" or (member.status, to_status) in cls.REASON_REQUIRED
        if needs_reason:
            if not reason or not reason.strip():
                raise MemberError("reason_required")
            reason = reason.strip()

        # KYC gate (ADR-0023 §D4)
        if to_status == "active":
            policy = cls.policy_for_tenant(member.tenant_id)
            KycService.assert_kyc_satisfied(member, policy)

        # Financial gate (no-op in Phase 2; Phase 3 and 4 will fill in)
        if to_status == "exited":
            cls._assert_no_open_balances(member)
            cls._assert_no_outstanding_debt(member)

        member.status = to_status
        member.status_reason = reason
        db.session.add(member)
        db.session.flush()
        db.session.commit()

        cls._emit_signal(member, to_status, actor_id)

    # -- no-op gates (Phase 3/4) ---------------------------------------

    @staticmethod
    def _assert_no_open_balances(member) -> None:
        """Refuse exit when the member has open balances.

        No-op in Phase 2 (no accounts exist yet). Phase 3 replaces
        the body with a call to ``SavingsService``.
        """
        return None

    @staticmethod
    def _assert_no_outstanding_debt(member) -> None:
        """Refuse exit when the member has outstanding loans.

        No-op in Phase 2. Phase 4 replaces the body.
        """
        return None
