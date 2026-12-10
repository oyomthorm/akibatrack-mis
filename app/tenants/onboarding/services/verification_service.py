"""
Anti-bot verification (Cloudflare Turnstile) and email verification
token handling.

Turnstile is optional. When TURNSTILE_SECRET_KEY is empty (dev), the
check is skipped. When set, the field `cf-turnstile-response` in the
POST body is verified against Cloudflare's siteverify endpoint.
"""

from __future__ import annotations

import hashlib
import secrets

from flask import current_app

from app.core.egress import post as egress_post


class VerificationService:
    # ---- Turnstile -----------------------------------------------------

    @staticmethod
    def is_turnstile_enabled() -> bool:
        return bool(current_app.config.get("TURNSTILE_SECRET_KEY"))

    @staticmethod
    def verify_turnstile(token: str | None, remote_ip: str | None) -> bool:
        """
        Verify a Turnstile response token.

        Returns True if:
          - Turnstile is disabled (dev), OR
          - Cloudflare's siteverify endpoint confirms the token.
        """
        if not VerificationService.is_turnstile_enabled():
            return True
        if not token:
            return False
        try:
            r = egress_post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={
                    "secret": current_app.config["TURNSTILE_SECRET_KEY"],
                    "response": token,
                    "remoteip": remote_ip or "",
                },
                timeout=10,
            )
            data = r.json()
            return bool(data.get("success"))
        except Exception:
            current_app.logger.exception("Turnstile verification failed")
            return False

    # ---- Email verification tokens ------------------------------------

    @staticmethod
    def new_token() -> tuple[str, str]:
        """Return (raw_token, sha256_hash)."""
        raw = secrets.token_urlsafe(32)
        return raw, hashlib.sha256(raw.encode()).hexdigest()

    @staticmethod
    def hash_token(raw: str) -> str:
        return hashlib.sha256(raw.encode()).hexdigest()

    @staticmethod
    def token_ttl_hours() -> int:
        return 24
