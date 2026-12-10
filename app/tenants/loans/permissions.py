"""Loans permissions. Mapped in app/core/security/rbac.py.

The extension block is _PHASE4_LOANS_PERMISSIONS. See
docs/22_expanded_repository_tree.md §"Permissions catalogue".
"""

LOANS_READ = "loans.read"
LOANS_APPLY = "loans.apply"
LOANS_REVIEW = "loans.review"
LOANS_APPROVE = "loans.approve"
LOANS_APPROVE_LARGE = "loans.approve.large"
LOANS_REJECT = "loans.reject"
LOANS_REPAY = "loans.repay"  # ← new (Part 5)
LOANS_PRODUCT_MANAGE = "loans.product.manage"
LOANS_DISBURSE = "loans.disburse"
LOANS_WRITEOFF = "loans.writeoff"
LOANS_PROVISION_RUN = "loans.provision.run"
# Phase 10.1 -- collateral register CRUD (create, release, foreclose, attach)
LOANS_COLLATERAL_MANAGE = "loans.collateral.manage"
LOANS_RESTRUCTURE = "loans.restructure"

ALL = (
    LOANS_READ,
    LOANS_APPLY,
    LOANS_REVIEW,
    LOANS_APPROVE,
    LOANS_APPROVE_LARGE,
    LOANS_REJECT,
    LOANS_REPAY,
    LOANS_PRODUCT_MANAGE,
    LOANS_DISBURSE,
    LOANS_WRITEOFF,
    LOANS_PROVISION_RUN,
    LOANS_RESTRUCTURE,
)
