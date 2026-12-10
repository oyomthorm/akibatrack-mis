"""Permission strings for the shares module.

Six permissions:

  * ``shares.read``               — view products, accounts, register
  * ``shares.transact``           — purchase, redeem, transfer
  * ``shares.product.manage``     — create, edit, activate a product
  * ``shares.override_minimum``   — manager override of the below-minimum
                                    refusal (ADR-0026 §D5)
  * ``shares.dividend.declare``   — declare a dividend and run the
                                    allocation (ADR-0029 §D10)
  * ``shares.dividend.read``      — view the dividend register and
                                    a declaration's per-member detail

The role mapping lives in ``app/core/security/rbac.py``; this module
only names the permissions.
"""

SHARES_READ = "shares.read"
SHARES_TRANSACT = "shares.transact"
SHARES_PRODUCT_MANAGE = "shares.product.manage"
SHARES_OVERRIDE_MINIMUM = "shares.override_minimum"
SHARES_DIVIDEND_DECLARE = "shares.dividend.declare"
SHARES_DIVIDEND_READ = "shares.dividend.read"


ALL = (
    SHARES_READ,
    SHARES_TRANSACT,
    SHARES_PRODUCT_MANAGE,
    SHARES_OVERRIDE_MINIMUM,
    SHARES_DIVIDEND_DECLARE,
    SHARES_DIVIDEND_READ,
)


__all__ = [
    "SHARES_READ",
    "SHARES_TRANSACT",
    "SHARES_PRODUCT_MANAGE",
    "SHARES_OVERRIDE_MINIMUM",
    "SHARES_DIVIDEND_DECLARE",
    "SHARES_DIVIDEND_READ",
    "ALL",
]
