"""Savings product catalogue.

Owns the ``savings_products`` and ``savings_product_rates`` tables.

Design notes
------------
* Rates are append-only (ADR-0024 §D4). The authoritative rate for a
  given day is the ``SavingsProductRate`` row with the most recent
  ``effective_from`` on or before that day. The ``interest_rate``
  column on ``SavingsProduct`` is a denormalised cache of that latest
  value, kept in sync here for display.
* There are no tier bounds in the schema. A "tiered" product is a
  product whose accrual engine (Part 4) splits by balance; the
  catalogue does not need to know how. ``set_rate`` therefore takes
  only a rate and an effective date.
* Validation is pure and fail-fast. The duplicate checks below are a
  courtesy; the unique constraints are the truth and are caught via
  SAVEPOINTs so a lost race cannot poison the caller's transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.savings.models import SavingsProduct, SavingsProductRate

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

# Must match the CHECK constraint on savings_products.interest_method.
INTEREST_METHODS = ("flat", "average_daily_balance", "tiered")

_CODE_MAX = 20
_NAME_MAX = 80

_MONEY = Decimal("0.01")  # NUMERIC(18, 2)
_RATE = Decimal("0.01")  # NUMERIC(5, 2), so 0.00 .. 999.99
_RATE_MAX = Decimal("999.99")

# Fields ``update_product`` will accept. ``code`` is immutable — it is
# the stable key a savings account or report may reference. The rate
# cache is deliberately not here: it moves only through ``set_rate``.
_UPDATABLE = frozenset(
    {
        "name",
        "description",
        "interest_method",
        "minimum_balance",
        "monthly_fee",
        "term_months",
    }
)


class ProductError(Exception):
    """A savings-product operation cannot be completed as requested."""


class ProductNotFound(ProductError):
    """The requested product does not exist in the current tenant."""


# ---------------------------------------------------------------------------
# Validation helpers (pure)
# ---------------------------------------------------------------------------


def normalise_code(raw: object) -> str:
    """Return a canonical product code, or raise ``ProductError``."""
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


def _to_money(value: object, field: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ProductError(f"{field} must be a number")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProductError(f"{field} must be a number") from exc
    if not amount.is_finite():
        raise ProductError(f"{field} must be a finite number")
    if amount < 0:
        raise ProductError(f"{field} must be non-negative")
    return amount.quantize(_MONEY)


def _to_rate(value: object, field: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ProductError(f"{field} must be a number")
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProductError(f"{field} must be a number") from exc
    if not rate.is_finite():
        raise ProductError(f"{field} must be a finite number")
    if rate < 0:
        raise ProductError(f"{field} must be non-negative")
    if rate > _RATE_MAX:
        raise ProductError(f"{field} must be at most {_RATE_MAX}")
    return rate.quantize(_RATE)


def _require_choice(value: object, choices: Sequence[str], field: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise ProductError(f"{field} must be one of: {', '.join(choices)}")
    return value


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


def _validate_date(raw: object, field: str) -> date:
    if isinstance(raw, datetime) or not isinstance(raw, date):
        raise ProductError(f"{field} must be a date")
    return raw


def _validate_term_months(raw: object) -> int | None:
    """Return ``None`` or a strictly positive integer."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise ProductError("term_months must be a positive integer or None")
    return raw


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_products(*, active_only: bool = False) -> list[SavingsProduct]:
    """Return the current tenant's products, ordered by code."""
    tenant_id = get_tenant_id()
    stmt = select(SavingsProduct).where(SavingsProduct.tenant_id == tenant_id)
    if active_only:
        stmt = stmt.where(SavingsProduct.active.is_(True))
    stmt = stmt.order_by(SavingsProduct.code.asc())
    return list(db.session.execute(stmt).scalars().all())


def get_product(product_id: int) -> SavingsProduct:
    """Return one product by id, or raise ``ProductNotFound``."""
    tenant_id = get_tenant_id()
    product = db.session.execute(
        select(SavingsProduct).where(
            SavingsProduct.tenant_id == tenant_id,
            SavingsProduct.id == product_id,
        )
    ).scalar_one_or_none()
    if product is None:
        raise ProductNotFound(f"savings product {product_id} not found")
    return product


def get_product_by_code(code: str) -> SavingsProduct:
    """Return one product by canonical code, or raise ``ProductNotFound``."""
    tenant_id = get_tenant_id()
    normalised = normalise_code(code)
    product = db.session.execute(
        select(SavingsProduct).where(
            SavingsProduct.tenant_id == tenant_id,
            SavingsProduct.code == normalised,
        )
    ).scalar_one_or_none()
    if product is None:
        raise ProductNotFound(f"savings product {normalised!r} not found")
    return product


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def create_product(
    *,
    code: object,
    name: object,
    description: object = None,
    interest_method: object = "average_daily_balance",
    interest_rate: object = Decimal("0.00"),
    minimum_balance: object = Decimal("0.00"),
    monthly_fee: object = Decimal("0.00"),
    term_months: object = None,
    active: object = True,
) -> SavingsProduct:
    """Create a product.

    ``interest_rate`` is written to the product's display cache. No
    ``SavingsProductRate`` row is created — rate history begins when
    ``set_rate`` is first called. This matches the model's intent: the
    cache is a convenience, the rate rows are the record.
    """
    tenant_id = get_tenant_id()

    # --- pure validation, fail fast ---
    clean_code = normalise_code(code)
    clean_name = _validate_name(name)
    clean_description = _validate_description(description)
    clean_method = _require_choice(interest_method, INTEREST_METHODS, "interest_method")
    clean_rate = _to_rate(interest_rate, "interest_rate")
    clean_min_balance = _to_money(minimum_balance, "minimum_balance")
    clean_fee = _to_money(monthly_fee, "monthly_fee")
    clean_term = _validate_term_months(term_months)

    # --- courtesy duplicate check ---
    existing = db.session.execute(
        select(SavingsProduct.id).where(
            SavingsProduct.tenant_id == tenant_id,
            SavingsProduct.code == clean_code,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ProductError(f"a product with code {clean_code!r} already exists")

    product = SavingsProduct(
        tenant_id=tenant_id,
        code=clean_code,
        name=clean_name,
        description=clean_description,
        interest_method=clean_method,
        interest_rate=clean_rate,
        minimum_balance=clean_min_balance,
        monthly_fee=clean_fee,
        term_months=clean_term,
        active=bool(active),
    )

    try:
        with db.session.begin_nested():
            db.session.add(product)
            db.session.flush()
    except IntegrityError as exc:
        raise ProductError(f"a product with code {clean_code!r} already exists") from exc

    return product


def update_product(product_id: int, **fields: object) -> SavingsProduct:
    """Update the mutable fields of an existing product.

    ``code`` and the rate cache are immutable through this function.
    Passing either, or an unknown key, raises before any DB read.
    """
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ProductError(f"unknown or immutable product fields: {sorted(unknown)}")

    product = get_product(product_id)

    if "name" in fields:
        product.name = _validate_name(fields["name"])
    if "description" in fields:
        product.description = _validate_description(fields["description"])
    if "interest_method" in fields:
        product.interest_method = _require_choice(
            fields["interest_method"], INTEREST_METHODS, "interest_method"
        )
    if "minimum_balance" in fields:
        product.minimum_balance = _to_money(fields["minimum_balance"], "minimum_balance")
    if "monthly_fee" in fields:
        product.monthly_fee = _to_money(fields["monthly_fee"], "monthly_fee")
    if "term_months" in fields:
        product.term_months = _validate_term_months(fields["term_months"])

    db.session.flush()
    return product


def activate_product(product_id: int) -> SavingsProduct:
    product = get_product(product_id)
    product.active = True
    db.session.flush()
    return product


def deactivate_product(product_id: int) -> SavingsProduct:
    product = get_product(product_id)
    product.active = False
    db.session.flush()
    return product


# ---------------------------------------------------------------------------
# Rates
# ---------------------------------------------------------------------------


def set_rate(
    product_id: int,
    *,
    annual_rate: object,
    effective_from: object,
) -> SavingsProductRate:
    """Append a rate row and refresh the product's display cache."""
    clean_rate = _to_rate(annual_rate, "annual_rate")
    when = _validate_date(effective_from, "effective_from")

    tenant_id = get_tenant_id()
    product = get_product(product_id)

    # --- courtesy duplicate check on (product, effective_from) ---
    dup = db.session.execute(
        select(SavingsProductRate.id).where(
            SavingsProductRate.tenant_id == tenant_id,
            SavingsProductRate.product_id == product.id,
            SavingsProductRate.effective_from == when,
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ProductError(f"a rate already exists for effective_from={when.isoformat()}")

    row = SavingsProductRate(
        tenant_id=tenant_id,
        product_id=product.id,
        effective_from=when,
        annual_rate=clean_rate,
    )
    try:
        with db.session.begin_nested():
            db.session.add(row)
            db.session.flush()
    except IntegrityError as exc:
        raise ProductError("a rate already exists for this effective date") from exc

    # Refresh the product's display cache from the newest rate row.
    latest = db.session.execute(
        select(SavingsProductRate)
        .where(
            SavingsProductRate.tenant_id == tenant_id,
            SavingsProductRate.product_id == product.id,
        )
        .order_by(SavingsProductRate.effective_from.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest is not None:
        product.interest_rate = latest.annual_rate
    db.session.flush()
    return row


def rate_in_force(
    product_id: int,
    as_of: date | None = None,
) -> SavingsProductRate | None:
    """The rate row in force on ``as_of`` (default: today).

    The latest ``effective_from`` on or before ``as_of`` wins. Returns
    ``None`` if no rate has yet taken effect — the accrual engine must
    treat that as "no interest accrues", not as an error.
    """
    when = as_of if as_of is not None else date.today()
    _validate_date(when, "as_of")

    tenant_id = get_tenant_id()
    get_product(product_id)  # existence + tenant boundary

    return db.session.execute(
        select(SavingsProductRate)
        .where(
            SavingsProductRate.tenant_id == tenant_id,
            SavingsProductRate.product_id == product_id,
            SavingsProductRate.effective_from <= when,
        )
        .order_by(SavingsProductRate.effective_from.desc())
        .limit(1)
    ).scalar_one_or_none()


def rate_history(product_id: int) -> list[SavingsProductRate]:
    """Every rate row for a product, newest first."""
    tenant_id = get_tenant_id()
    get_product(product_id)
    stmt = (
        select(SavingsProductRate)
        .where(
            SavingsProductRate.tenant_id == tenant_id,
            SavingsProductRate.product_id == product_id,
        )
        .order_by(SavingsProductRate.effective_from.desc())
    )
    return list(db.session.execute(stmt).scalars().all())
