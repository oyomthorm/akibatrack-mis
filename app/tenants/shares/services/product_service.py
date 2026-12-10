"""Share product catalogue (ADR-0026).

Owns the ``share_products`` table. Simpler than the savings
equivalent: shares have no rate history, only a par value and a
minimum.

``par_value`` is immutable after creation. Changing it would
retroactively revalue every member's holding — a member with 100
shares at 10,000 UGX is worth 1,000,000 UGX, and the SACCO has
collected exactly that. Changing the par value to 15,000 would
suddenly make those shares worth 1,500,000 with no cash behind them.
If a SACCO needs a different par value, they create a new product
and migrate the members deliberately.

``minimum_shares`` is mutable. ADR-0026 §D10: the minimum is a live
value; changing it is a by-laws decision that applies to subsequent
redemptions.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.shares.models import ShareProduct

_CODE_MAX = 20
_NAME_MAX = 80
_MONEY = Decimal("0.01")


#: Fields ``update_product`` accepts. ``code`` and ``par_value`` are
#: deliberately absent — see module docstring.
_UPDATABLE = frozenset(
    {
        "name",
        "description",
        "minimum_shares",
    }
)


class ProductError(Exception):
    """A share-product operation cannot be completed as requested."""


class ProductNotFound(ProductError):
    """The requested share product does not exist in the current tenant."""


# ---------------------------------------------------------------------------
# Pure validation
# ---------------------------------------------------------------------------


def normalise_code(raw: object) -> str:
    if not isinstance(raw, str):
        raise ProductError("code must be a string")
    code = raw.strip().lower().replace(" ", "_").replace("-", "_")
    if not code:
        raise ProductError("code is required")
    if len(code) > _CODE_MAX:
        raise ProductError(f"code must be at most {_CODE_MAX} characters")
    if not all(ch.isalnum() or ch == "_" for ch in code):
        raise ProductError("code may contain only letters, digits, and underscores")
    if code[0].isdigit():
        raise ProductError("code must not begin with a digit")
    return code


def _validate_name(raw: object) -> str:
    if not isinstance(raw, str):
        raise ProductError("name must be a string")
    name = raw.strip()
    if not name:
        raise ProductError("name is required")
    if len(name) > _NAME_MAX:
        raise ProductError(f"name must be at most {_NAME_MAX} characters")
    return name


def _validate_description(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ProductError("description must be a string or None")
    return raw


def _to_par_value(value: object) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ProductError("par_value must be a number")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProductError("par_value must be a number") from exc
    if not amount.is_finite():
        raise ProductError("par_value must be a finite number")
    if amount <= 0:
        raise ProductError("par_value must be positive")
    return amount.quantize(_MONEY)


def _to_minimum_shares(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProductError("minimum_shares must be an integer")
    if value < 0:
        raise ProductError("minimum_shares must be non-negative")
    return value


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_products(*, active_only: bool = False) -> list[ShareProduct]:
    tenant_id = get_tenant_id()
    stmt = select(ShareProduct).where(ShareProduct.tenant_id == tenant_id)
    if active_only:
        stmt = stmt.where(ShareProduct.active.is_(True))
    stmt = stmt.order_by(ShareProduct.code.asc())
    return list(db.session.execute(stmt).scalars().all())


def get_product(product_id: int) -> ShareProduct:
    tenant_id = get_tenant_id()
    product = db.session.execute(
        select(ShareProduct).where(
            ShareProduct.tenant_id == tenant_id,
            ShareProduct.id == product_id,
        )
    ).scalar_one_or_none()
    if product is None:
        raise ProductNotFound(f"share product {product_id} not found")
    return product


def get_product_by_code(code: str) -> ShareProduct:
    tenant_id = get_tenant_id()
    normalised = normalise_code(code)
    product = db.session.execute(
        select(ShareProduct).where(
            ShareProduct.tenant_id == tenant_id,
            ShareProduct.code == normalised,
        )
    ).scalar_one_or_none()
    if product is None:
        raise ProductNotFound(f"share product {normalised!r} not found")
    return product


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def create_product(
    *,
    code: object,
    name: object,
    par_value: object,
    description: object = None,
    minimum_shares: object = 0,
    active: object = True,
) -> ShareProduct:
    tenant_id = get_tenant_id()

    clean_code = normalise_code(code)
    clean_name = _validate_name(name)
    clean_description = _validate_description(description)
    clean_par_value = _to_par_value(par_value)
    clean_minimum = _to_minimum_shares(minimum_shares)

    existing = db.session.execute(
        select(ShareProduct.id).where(
            ShareProduct.tenant_id == tenant_id,
            ShareProduct.code == clean_code,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ProductError(f"a product with code {clean_code!r} already exists")

    product = ShareProduct(
        tenant_id=tenant_id,
        code=clean_code,
        name=clean_name,
        description=clean_description,
        par_value=clean_par_value,
        minimum_shares=clean_minimum,
        active=bool(active),
    )
    try:
        with db.session.begin_nested():
            db.session.add(product)
            db.session.flush()
    except IntegrityError as exc:
        raise ProductError(f"a product with code {clean_code!r} already exists") from exc

    return product


def update_product(product_id: int, **fields: object) -> ShareProduct:
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ProductError(f"unknown or immutable product fields: {sorted(unknown)}")
    product = get_product(product_id)

    if "name" in fields:
        product.name = _validate_name(fields["name"])
    if "description" in fields:
        product.description = _validate_description(fields["description"])
    if "minimum_shares" in fields:
        product.minimum_shares = _to_minimum_shares(fields["minimum_shares"])

    db.session.flush()
    return product


def activate_product(product_id: int) -> ShareProduct:
    product = get_product(product_id)
    product.active = True
    db.session.flush()
    return product


def deactivate_product(product_id: int) -> ShareProduct:
    product = get_product(product_id)
    product.active = False
    db.session.flush()
    return product
