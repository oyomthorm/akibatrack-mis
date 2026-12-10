"""OTP service for the member portal (ADR-0050 section 2.1).

    send(member_no)
        -> look up member, generate 6-digit code, store Argon2 hash,
           enqueue SMS. Silent on lookup failure (no enumeration).
           Rate limit: 3 sends per member per hour.

    verify(member_no, code)
        -> return member_id on success, None otherwise. Increments
           attempts on mismatch, consumes row on match.
           Rate limit: 5 verify attempts per row.

Design rules:
  - Mirrors `PasswordResetService` structurally (class + classmethods,
    TTL constants, private helpers). Differs in hashing primitive: the
    OTP is 6 digits (low entropy), so SHA-256 would be brute-forceable
    in seconds. Argon2id via `hash_password`/`verify_password` from
    `app.core.security.passwords` is the same primitive used for User
    passwords. See ADR-0050 R2.1.
  - No `User` row. Session binds to `member_id` directly (ADR-0050
    section 2.1, item 17).
  - Anti-enumeration: `send()` returns silently on unknown member and
    on rate-limit hit. The HTTP route always returns 200 regardless.
  - Caller must set tenant context (via `use_tenant`/`set_tenant`)
    before calling. The service does not set tenant context itself.
  - The plaintext 6-digit code travels to the SMS pipeline via
    `SmsService.enqueue(context={"code": ..., ...})`. `sms_outbox`
    retains it in `context_json` until the outbox row is purged. This
    matches existing SMS context handling; retention-purge follow-up
    is tracked in Phase 7.5 backlog.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from ....core.security.passwords import hash_password, verify_password
from ....extensions import db
from ...members.models import Member
from ...notifications.services.sms_service import SmsService
from ..models import MemberOtp


class OtpService:
    OTP_TTL = timedelta(minutes=10)
    SENDS_PER_HOUR = 3
    ATTEMPTS_PER_ROW = 5

    # ------------------------------------------------------------------
    # Send
    # ------------------------------------------------------------------

    @staticmethod
    def _effective_send_limit() -> int:
        """SENDS_PER_HOUR, but relaxed in dev/testing.

        Production SACCOs need the strict 3/hour cap -- it is a real
        anti-abuse control (SMS quota, phone-number enumeration cost).
        But dev iteration on the OTP flow (login screen, verify screen,
        watcher) hits it within minutes. When Flask is in DEBUG or
        TESTING mode, allow a much higher limit so local iteration is
        not blocked. Production runs neither, so behavior is unchanged.

        Precedence:
          1. OTP_SEND_LIMIT_OVERRIDE config -- explicit override. Used
             by tests that need to exercise the production gate while
             TESTING is True (see test_send_rate_limit_3_per_hour).
          2. TESTING or DEBUG -- relax to 1000 for dev iteration.
          3. Fall back to SENDS_PER_HOUR (3) in production.
        """
        try:
            from flask import current_app

            override = current_app.config.get("OTP_SEND_LIMIT_OVERRIDE")
            if override is not None:
                return int(override)
            if current_app.config.get("TESTING") or current_app.debug:
                return 1000
        except Exception:
            pass
        return OtpService.SENDS_PER_HOUR

    @staticmethod
    def send(member_no: str) -> None:
        """Generate + SMS an OTP. Silent on any failure (no oracle).

        Callers MUST return the same HTTP response regardless of
        whether the member existed, was rate limited, or the SMS was
        successfully enqueued (ADR-0050 section 2.1).
        """
        member = OtpService._find_member(member_no)
        if member is None:
            return

        sends = OtpService._sends_in_last_hour(member.id)
        limit = OtpService._effective_send_limit()
        if sends >= limit:
            # Best-effort log for visibility; HTTP response stays a
            # generic 200 (anti-enumeration). Debugging a "why didn't
            # the OTP fire" question without this line is impossible.
            import logging

            logging.getLogger(__name__).info(
                "OTP send rate-limited for member %s (sends_last_hour=%s, limit=%s)",
                member.id,
                sends,
                limit,
            )
            return

        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = datetime.now(UTC) + OtpService.OTP_TTL

        row = MemberOtp(
            tenant_id=member.tenant_id,
            member_id=member.id,
            code_hash=hash_password(code),
            expires_at=expires_at,
            # Explicit created_at overrides TimestampMixin's naive
            # datetime.utcnow default. Session TZ is not UTC (this
            # environment: Africa/Nairobi), so a naive default stored
            # as if it were local shifts the actual instant by the
            # offset, breaking _sends_in_last_hour's tz-aware compare.
            # See test_send_rate_limit_3_per_hour.
            created_at=datetime.now(UTC),
        )
        db.session.add(row)
        db.session.flush()

        try:
            SmsService.enqueue(
                member,
                "member_otp",
                {
                    "code": code,
                    "expires_minutes": int(OtpService.OTP_TTL.total_seconds() / 60),
                },
                critical=True,
            )
        except Exception:
            # SMS is best-effort; the OTP row still persists so the
            # member can retry. Log for visibility.
            import logging

            logging.getLogger(__name__).exception(
                "Failed to enqueue OTP SMS for member %s", member.id
            )

        db.session.commit()

    # ------------------------------------------------------------------
    # Verify
    # ------------------------------------------------------------------

    @staticmethod
    def verify(member_no: str, code: str) -> int | None:
        """Return member_id on success, None otherwise.

        Success means: a live (unexpired, unconsumed, under-limit) row
        exists for this member, and the code matches its hash. On
        failure, the row's `attempts` is incremented; after
        ATTEMPTS_PER_ROW the row is effectively dead and a fresh
        `send()` is required.
        """
        member = OtpService._find_member(member_no)
        if member is None:
            return None

        now = datetime.now(UTC)
        row = (
            MemberOtp.query.filter_by(member_id=member.id, consumed_at=None)
            .filter(MemberOtp.expires_at > now)
            .filter(MemberOtp.attempts < OtpService.ATTEMPTS_PER_ROW)
            .order_by(MemberOtp.created_at.desc())
            .first()
        )
        if row is None:
            return None

        if not verify_password(code, row.code_hash):
            row.attempts += 1
            db.session.commit()
            return None

        row.consumed_at = now
        db.session.commit()
        return member.id

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_member(member_no: str) -> Member | None:
        """Blind lookup by member_no within the current tenant context."""
        if not member_no:
            return None
        return Member.query.filter_by(member_no=member_no.strip()).first()

    @staticmethod
    def _sends_in_last_hour(member_id: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(hours=1)
        return (
            MemberOtp.query.filter(MemberOtp.member_id == member_id)
            .filter(MemberOtp.created_at >= cutoff)
            .count()
        )
