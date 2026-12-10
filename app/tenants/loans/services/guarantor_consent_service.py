"""
Guarantor SMS consent tokens (ADR-0050 R7).

    issue_for(guarantor)          -> (plaintext, token_row)
    validate(token, tenant_id)    -> ConsentLookup
    record_decision(token, decision, tenant_id) -> ConsentLookup

Design rules (R7 D1):
  - Only the SHA-256 hex digest of the token is stored. Plaintext
    exists only in the SMS link.
  - Tokens expire after 7 days (R7 D1, §3.3).
  - Tokens are single-use: ``used_at`` set on accept or decline.
  - Prior unused tokens for the same guarantor are invalidated on
    issue, so only one active link per guarantor at a time.

The service does not enqueue SMS (that is the caller's job, commit 3)
and does not auto-submit the application (R7 D5: controller).
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.extensions import db
from app.tenants.loans.models import (
    GuarantorConsentToken,
    LoanGuarantor,
)

from . import guarantor_service


class ConsentError(Exception):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


@dataclass
class ConsentLookup:
    """Result of a token lookup or decision record.

    ``outcome`` is one of:
        fresh      - valid, unused, unexpired; decision not yet recorded
        repeat     - already used with the same decision (idempotent)
        conflict   - already used with the opposite decision
        used       - used; caller must inspect ``decision``
        expired    - passed ``expires_at`` before use
        not_found  - unknown token, or FK-cascaded guarantor
    """

    outcome: str
    guarantor: LoanGuarantor | None = None
    token_row: GuarantorConsentToken | None = None


class GuarantorConsentService:
    TTL = timedelta(days=7)
    TOKEN_BYTES = 32  # ~43 chars in URL-safe base64

    @staticmethod
    def hash_token(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode()).hexdigest()

    @staticmethod
    def issue_for(
        guarantor: LoanGuarantor,
    ) -> tuple[str, GuarantorConsentToken]:
        """Issue a fresh consent token for a proposed guarantor.

        Invalidates any earlier unused token for the same guarantor.
        Returns ``(plaintext, token_row)``. The caller is responsible
        for sending the SMS; this method does not enqueue.

        Refuses if the guarantor is not ``proposed``; a consented or
        declined guarantor has no pending decision to record.
        """
        if guarantor.status != "proposed":
            raise ConsentError(
                "not_proposed",
                f"Guarantor is in state {guarantor.status!r}; only "
                "'proposed' can receive a consent token.",
            )

        plaintext = secrets.token_urlsafe(GuarantorConsentService.TOKEN_BYTES)
        token_hash = GuarantorConsentService.hash_token(plaintext)
        now = datetime.now(UTC)
        expires_at = now + GuarantorConsentService.TTL

        GuarantorConsentToken.query.filter_by(
            guarantor_id=guarantor.id,
            used_at=None,
        ).update({"used_at": now})

        row = GuarantorConsentToken(
            tenant_id=guarantor.tenant_id,
            guarantor_id=guarantor.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.session.add(row)
        db.session.commit()
        return plaintext, row

    @staticmethod
    def validate(
        token: str,
        tenant_id: int | None = None,
    ) -> ConsentLookup:
        """Look up a consent token without mutating.

        Returns ``ConsentLookup`` with outcome in
        ``{fresh, used, expired, not_found}``.
        """
        if not token:
            return ConsentLookup(outcome="not_found")

        token_hash = GuarantorConsentService.hash_token(token)
        query = GuarantorConsentToken.query.filter_by(token_hash=token_hash)
        if tenant_id is not None:
            query = query.filter_by(tenant_id=tenant_id)
        row = query.first()
        if row is None:
            return ConsentLookup(outcome="not_found")

        guarantor = db.session.get(LoanGuarantor, row.guarantor_id)
        if guarantor is None:
            # FK CASCADE prevents this; belt-and-suspenders.
            return ConsentLookup(outcome="not_found")

        if row.used_at is not None:
            return ConsentLookup(
                outcome="used",
                guarantor=guarantor,
                token_row=row,
            )

        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires < datetime.now(UTC):
            return ConsentLookup(
                outcome="expired",
                guarantor=guarantor,
                token_row=row,
            )

        return ConsentLookup(
            outcome="fresh",
            guarantor=guarantor,
            token_row=row,
        )

    @staticmethod
    def record_decision(
        token: str,
        decision: str,
        tenant_id: int | None = None,
    ) -> ConsentLookup:
        """Record a consent decision and transition the guarantor.

        Returns ``ConsentLookup`` with outcome in
        ``{fresh, repeat, conflict, used, expired, not_found}``.
        ``repeat`` means the same decision was already recorded
        (idempotent 200); ``conflict`` means the opposite (409).

        Raises ``ConsentError('invalid_decision')`` for anything other
        than ``'accepted'`` or ``'declined'``.
        """
        if decision not in ("accepted", "declined"):
            raise ConsentError(
                "invalid_decision",
                f"decision must be 'accepted' or 'declined'; got {decision!r}",
            )

        lookup = GuarantorConsentService.validate(token, tenant_id)
        if lookup.outcome == "used" and lookup.token_row is not None:
            if lookup.token_row.decision == decision:
                return ConsentLookup(
                    outcome="repeat",
                    guarantor=lookup.guarantor,
                    token_row=lookup.token_row,
                )
            return ConsentLookup(
                outcome="conflict",
                guarantor=lookup.guarantor,
                token_row=lookup.token_row,
            )
        if lookup.outcome != "fresh":
            return lookup

        guarantor = lookup.guarantor
        token_row = lookup.token_row
        if guarantor is None or token_row is None:
            return lookup

        try:
            if decision == "accepted":
                guarantor_service.accept(guarantor, actor_id=None)
            else:
                guarantor_service.decline(guarantor, actor_id=None)
        except guarantor_service.GuarantorError as exc:
            if exc.code == "invalid_state_transition":
                # A concurrent request won the race; re-read token.
                fresh = GuarantorConsentService.validate(token, tenant_id)
                if fresh.outcome == "used" and fresh.token_row is not None:
                    same = fresh.token_row.decision == decision
                    return ConsentLookup(
                        outcome="repeat" if same else "conflict",
                        guarantor=fresh.guarantor,
                        token_row=fresh.token_row,
                    )
            raise

        token_row.used_at = datetime.now(UTC)
        token_row.decision = decision
        db.session.commit()

        return ConsentLookup(
            outcome="fresh",
            guarantor=guarantor,
            token_row=token_row,
        )
