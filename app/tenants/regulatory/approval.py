"""Maker-checker helpers for regulatory returns (ADR-0046 D3).

The Phase 5 maker-checker service
(app/tenants/savings/services/maker_checker_service.py) is
savings-specific: it takes an amount and physical teller credentials.
It cannot be reused here. What IS reused is the pattern: a domain
error with refusal codes, an RBAC permission check, and the distinct-
user assertion.

Refusal codes mirror the Phase 5 vocabulary so callers (and any
future dashboard) can dispatch on the same code strings:
  * ``approval_required``            - no approver on the return
  * ``self_approval_refused``        - submitter == approver
  * ``approver_lacks_permission``    - approver's role lacks regulatory.approve
"""

from app.core.security.rbac import has_permission

REGULATORY_APPROVAL_PERMISSION = "regulatory.approve"


class ApprovalError(Exception):
    """Regulatory approval could not be satisfied."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def require_approval_permission(user):
    """Raise ApprovalError unless ``user`` holds regulatory.approve."""
    if user is None:
        raise ApprovalError("approver_lacks_permission", "no user")
    if not has_permission(user, REGULATORY_APPROVAL_PERMISSION):
        raise ApprovalError(
            "approver_lacks_permission",
            f"user {user.id} lacks {REGULATORY_APPROVAL_PERMISSION}",
        )
    return user


def require_distinct_approver(*, return_, submitter_id):
    """Raise ApprovalError unless ``return_`` has an approver distinct from ``submitter_id``."""
    if return_.approved_by is None:
        raise ApprovalError(
            "approval_required",
            f"Return {return_.id} has no approver",
        )
    if return_.approved_by == submitter_id:
        raise ApprovalError(
            "self_approval_refused",
            f"submitter {submitter_id} equals approver",
        )
    return return_.approved_by
