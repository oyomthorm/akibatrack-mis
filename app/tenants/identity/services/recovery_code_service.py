"""
Recovery codes for 2FA.

A user with a `totp_secret` can also authenticate with a recovery
code if they lose access to their authenticator app. Ten codes are
generated at enrolment. Each code is single-use.

Only the SHA-256 hash of each code is stored. The plaintext exists
only in the response that renders it once after enrolment.

Codes use an unambiguous alphabet: no `I`, `O`, `0`, or `1` to
reduce transcription errors. Displayed as `ABCDE-FGHIJ` for
readability; the hyphen is stripped before comparison.

Platform admins have users.tenant_id = NULL (migration 0010). Their
recovery_codes rows carry tenant_id = NULL too, and the RLS policy
recovery_codes_tenant_isolation admits them only via
    current_setting('app.is_platform_admin', true) = 'true'
(the tenant_id = current_tenant branch cannot match a NULL). Migration
0054 dropped NOT NULL on recovery_codes.tenant_id to permit those rows.

During unauthenticated flows -- 2FA enroll (form POST before
login_user) and 2FA challenge via recovery code -- current_user is
AnonymousUser, so app.before_request step 4 has not set the
is_platform_admin flag. _platform_admin_context fills that gap.

Contract: callers must pass a fresh (non-expired) user object. If the
user is expired (e.g. after a commit in the same request without
refresh), reading user.tenant_id may trigger a reload that RLS
rejects. In production, callers fetch the user immediately before
calling generate/verify.
"""

import hashlib
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime

from ....core.tenancy.context import is_platform_admin, set_platform_admin
from ....extensions import db
from ..models import RecoveryCode

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 10
DEFAULT_COUNT = 10


@contextmanager
def _platform_admin_context(*, user_id, tenant_id):
    """Raise the platform-admin flag while the block runs, if needed.

    Takes user_id and tenant_id as primitives so it can be called with
    expired user objects without triggering a lazy reload. No-op for
    tenant users -- their INSERT/SELECT is admitted via the
    tenant_id = current_tenant branch, and the flag must stay False so
    the strict policy remains strict.
    """
    needs = tenant_id is None and not is_platform_admin()
    if needs:
        set_platform_admin(True)
    try:
        yield
    finally:
        if needs:
            set_platform_admin(False)


class RecoveryCodeService:
    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    @staticmethod
    def generate(user, count: int = DEFAULT_COUNT) -> list[str]:
        """Generate `count` new codes for `user`.

        Deletes any existing codes for the user and replaces them.
        Returns the plaintext codes -- the only time they are visible.
        """
        uid = user.id
        tid = user.tenant_id
        with _platform_admin_context(user_id=uid, tenant_id=tid):
            RecoveryCode.query.filter_by(user_id=uid).delete()
            db.session.flush()

            plaintext_codes: list[str] = []
            for _ in range(count):
                raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
                plaintext_codes.append(raw)
                db.session.add(
                    RecoveryCode(
                        tenant_id=tid,
                        user_id=uid,
                        code_hash=RecoveryCodeService.hash_code(raw),
                    )
                )

            db.session.commit()
        return [RecoveryCodeService.format_for_display(c) for c in plaintext_codes]

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    @staticmethod
    def verify(user, code: str) -> bool:
        """Consume a recovery code. Returns True if valid.

        Normalizes the input: strips the display hyphen, uppercases,
        ignores spaces. A matching unused code is marked used and the
        function returns True. Otherwise returns False.
        """
        normalized = (code or "").strip().upper().replace("-", "").replace(" ", "")
        if not normalized:
            return False

        uid = user.id
        tid = user.tenant_id
        code_hash = RecoveryCodeService.hash_code(normalized)

        with _platform_admin_context(user_id=uid, tenant_id=tid):
            row = RecoveryCode.query.filter_by(
                user_id=uid, code_hash=code_hash, used_at=None
            ).first()
            if row is None:
                return False

            row.used_at = datetime.now(UTC)
            db.session.commit()
        return True

    @staticmethod
    def remaining(user) -> int:
        """Number of unused recovery codes for the user."""
        uid = user.id
        with _platform_admin_context(user_id=uid, tenant_id=user.tenant_id):
            return RecoveryCode.query.filter_by(user_id=uid, used_at=None).count()

    @staticmethod
    def revoke_all(user) -> int:
        """Delete every recovery code for the user. Returns count deleted."""
        uid = user.id
        with _platform_admin_context(user_id=uid, tenant_id=user.tenant_id):
            n = RecoveryCode.query.filter_by(user_id=uid).delete()
            db.session.commit()
        return n

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def hash_code(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode()).hexdigest()

    @staticmethod
    def format_for_display(code: str) -> str:
        """`ABCDEFGHIJ` -> `ABCDE-FGHIJ`."""
        return f"{code[:5]}-{code[5:]}"
