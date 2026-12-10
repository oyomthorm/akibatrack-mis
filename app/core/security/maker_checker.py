"""Generic maker-checker approver validation (ADR-0025 §D9, ADR-0058 D8).

One function -- ``validate_approver`` -- that answers the ADR-0025
§D4/§D5/§D7 questions:

  * Is this a real user in the same tenant?
  * Are the credentials correct?
  * Is the approver a different person from the maker? (§D4)
  * Does the approver hold the permission required for this approval? (§D5)

The threshold question (§D1/§D3) is NOT here: the caller decides whether
approval is required based on its own domain rules. This makes the
function reusable across:

  * Savings withdrawals / share redemptions -- caller uses
    ``savings.services.maker_checker_service.is_required`` for the
    threshold test, then calls here for the credential validation.
    (Savings keeps its own service for backward compatibility; debt
    [63] records the consolidation.)
  * Period close (ADR-0058 D4) -- no threshold, always requires two
    users. Caller validates here unconditionally.
  * DSR erase (ADR-0058 D4) -- same, no threshold.
  * Member PII export (ADR-0058 D4) -- same, no threshold.

Refusal codes match ADR-0025 §D5-D7 exactly so callers can map to
user-facing messages with the same dictionary they already use:

  * ``approval_required``           -- credentials not supplied
  * ``approval_invalid_credentials``-- username or password wrong
  * ``self_approval_refused``       -- approver == originator
  * ``approver_lacks_permission``   -- permission check failed
  * ``approver_not_found``          -- user lookup returned None
    (defensive; _verify_credentials folds this into invalid_credentials,
     so callers won't normally see it)

Cross-tenant safety: ``_verify_credentials`` filters on
``User.tenant_id == tenant_id``, so an approver from another tenant
cannot pass -- the lookup returns None and the caller gets
``approval_invalid_credentials``. There is no way to force a
cross-tenant approval with correct-looking credentials. RLS is the
second gate; this is the first.
"""

from __future__ import annotations


class ApproverError(Exception):
    """Approver validation failed. ``code`` matches ADR-0025 §D5-D7."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def validate_approver(
    *,
    tenant_id: int,
    originator_user_id: int,
    required_permission: str,
    approver_username: str | None,
    approver_password: str | None,
) -> int:
    """Validate the approver's credentials, identity, and permission.

    Returns the approver's user id on success.

    The caller is responsible for deciding *whether* approval is required
    before calling. Calling this with ``approver_username=None`` and
    ``approver_password=None`` raises ``ApproverError("approval_required")``
    -- the sentinel for "you told me approval is needed but didn't supply
    it."

    The permission ``required_permission`` is not always
    ``transactions.approve``:

      * Savings: ``transactions.approve`` (ADR-0025 §D5)
      * Period close: ``period.close`` (caller decides; ADR-0058 D4)
      * DSR erase: ``members.pii.erase``
      * PII export: ``members.pii.export``

    Passing ``has_permission`` the appropriate permission per call site is
    what makes this function reusable without a permission table here.

    Raises ``ApproverError`` with the appropriate code on failure. On
    success, the caller is expected to record the approver's user id in
    the resulting row's ``approved_by_user_id`` column and, if the
    domain needs it, emit a ``sod.critical_path_approved`` audit event
    (10.3b-3 wires the emission).
    """
    if not approver_username or not approver_password:
        raise ApproverError("approval_required")

    approver = _verify_credentials(
        tenant_id=tenant_id,
        username=approver_username,
        password=approver_password,
    )
    if approver is None:
        # Covers wrong username, wrong password, inactive user,
        # soft-deleted user, cross-tenant user. Deliberately not
        # distinguished -- ADR-0025 §D7 rationale.
        raise ApproverError("approval_invalid_credentials")

    if int(approver.id) == int(originator_user_id):
        raise ApproverError("self_approval_refused")

    if not _holds_permission(approver, required_permission):
        raise ApproverError("approver_lacks_permission")

    return int(approver.id)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _verify_credentials(*, tenant_id: int, username: str, password: str):
    """Return the User row on success, else ``None``.

    Mirrors ``savings.services.maker_checker_service._verify_credentials``
    but scoped to any tenant, not just savings. Folds every failure into
    ``None`` so the caller cannot distinguish "no such user" from
    "wrong password" -- ADR-0025 §D7 §H rejection rationale.
    """
    from ...extensions import db
    from ...tenants.identity.models import User

    user = (
        db.session.query(User)
        .filter(
            User.tenant_id == int(tenant_id),
            User.username == username,
            User.active.is_(True),
        )
        .one_or_none()
    )
    if user is None:
        return None
    if getattr(user, "deleted_at", None) is not None:
        return None

    # Password verification. The auth primitives live in
    # ``app.core.security.passwords`` (Phase 3 settled). Same call the
    # savings service uses.
    from ..security.passwords import verify_password

    if not verify_password(password, user.password_hash):
        return None
    return user


def _holds_permission(user, permission: str) -> bool:
    """True when ``user`` has ``permission``, including wildcards.

    Delegates to the RBAC module -- resource-wildcard (``savings.*``)
    and action-wildcard (``*.read``) forms are handled there, not here.
    """
    from ..security.rbac import has_permission

    return has_permission(user, permission)
