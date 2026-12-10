"""TOTP enforcement at login (Phase 4 hardening).

`ENFORCE_2FA_FOR_PRIVILEGED` in config declares intent. This module
is the enforcement. Called from the login route after password
validation, before `login_user()`.

Two distinct gates:

  requires_totp_enrollment(user)
      True when the user holds a privileged role (PRIVILEGED_ROLES
      from rbac.py) and has NO totp_secret. They must enroll before
      login completes. Redirect to identity.totp_enroll.

  requires_totp_verification(user)
      True when the user holds a privileged role and has a
      totp_secret. They must present a valid code. Redirect to
      identity.two_factor.

Both are no-ops when:
  - ENFORCE_2FA_FOR_PRIVILEGED is False (test config, or a SACCO
    that declines to enforce)
  - The user's role is not in PRIVILEGED_ROLES (teller, loan_officer,
    auditor, member, group roles)

PRIVILEGED_ROLES source of truth is rbac.py — do not duplicate the set.
"""

from __future__ import annotations

from flask import current_app

from .rbac import PRIVILEGED_ROLES


def requires_totp_enrollment(user) -> bool:
    """True if this login must divert to TOTP enrollment first."""
    if not current_app.config.get("ENFORCE_2FA_FOR_PRIVILEGED"):
        return False
    if user is None:
        return False
    role = getattr(user, "role", None)
    if role is None or getattr(role, "name", None) not in PRIVILEGED_ROLES:
        return False
    return not bool(getattr(user, "totp_secret", None))


def requires_totp_verification(user) -> bool:
    """True if this login must present a TOTP code to complete."""
    if not current_app.config.get("ENFORCE_2FA_FOR_PRIVILEGED"):
        return False
    if user is None:
        return False
    role = getattr(user, "role", None)
    if role is None or getattr(role, "name", None) not in PRIVILEGED_ROLES:
        return False
    return bool(getattr(user, "totp_secret", None))
