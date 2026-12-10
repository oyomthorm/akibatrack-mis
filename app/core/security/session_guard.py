"""Session invalidation on password change (Phase 4 hardening).

Two mechanisms, because Flask-Login and the JWT API use different
session models:

  Flask-Login cookie
      Carries the user id only. Invalidated by:
        - deleting the row from `user_sessions` (belt)
        - comparing `session["_tv"]` to `user.token_version` in
          `_load_user` (braces — see create_app)

  JWT access token
      Carries the `ver` claim. Invalidated by:
        - bumping `user.token_version`
        - revoke_all() also clears refresh tokens in Redis

The **braces** mechanism is what actually enforces Flask-Login session
invalidation. Without it, deleting rows from `user_sessions` has no
effect: `_load_user` reads the user from the id in the cookie and does
not consult `user_sessions`. See the create_app change below.

Call from every password-changing path:

    from app.core.security.session_guard import invalidate_all_sessions_for_user
    invalidate_all_sessions_for_user(user.id)
    db.session.commit()
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.extensions import db

logger = logging.getLogger(__name__)


def invalidate_all_sessions_for_user(user_id: int) -> int:
    """Delete every session row for ``user_id`` and bump token_version.

    Deleting `user_sessions` rows is the belt. Bumping `token_version`
    is the braces — the Flask-Login loader compares the version in
    the cookie to the DB version on every request, so bumping it kills
    every outstanding Flask-Login session on the next request.

    Returns the number of session rows deleted.

    Does not commit — the caller owns the transaction boundary.
    """
    from app.tenants.identity.models import User

    try:
        user = db.session.get(User, int(user_id))
        if user is not None:
            user.token_version = (user.token_version or 0) + 1

        result = db.session.execute(
            text("DELETE FROM user_sessions WHERE user_id = :uid"),
            {"uid": int(user_id)},
        )
        count = result.rowcount or 0
        logger.info(
            "Invalidated %d session(s) for user %s (password change)",
            count,
            user_id,
        )
        return count
    except Exception:
        logger.exception("Failed to invalidate sessions for user %s", user_id)
        return 0
