"""Permission strings for the savings module.

Declared here so routes, templates, and tests refer to one literal.
The role-to-permission mapping lives in ``app/core/security/rbac.py``;
this module only names the permissions.

See ``docs/26_phase3_plan.md`` §9 for the provisional role mapping.
"""

# Read products, accounts, and transactions.
SAVINGS_READ = "savings.read"

# Take a deposit, open an account, withdraw within the maker-checker
# threshold.
SAVINGS_TRANSACT = "savings.transact"

# Approve a withdrawal or adjustment above the maker-checker threshold
# (ADR-0025).
SAVINGS_APPROVE = "savings.approve"

# Create, edit, or deactivate a savings product; append a rate.
SAVINGS_PRODUCT_MANAGE = "savings.product.manage"


ALL = (
    SAVINGS_READ,
    SAVINGS_TRANSACT,
    SAVINGS_APPROVE,
    SAVINGS_PRODUCT_MANAGE,
)


__all__ = [
    "SAVINGS_READ",
    "SAVINGS_TRANSACT",
    "SAVINGS_APPROVE",
    "SAVINGS_PRODUCT_MANAGE",
    "ALL",
]
