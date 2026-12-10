"""Loan product CRUD.

Part 1: create, update, list, deactivate. Fee and rate management
land in a follow-up commit as Part 2 needs them.

## `approval_threshold` must be forwarded explicitly

ADR-0032 §D1 gives every loan product an `approval_threshold` that
sets the small-vs-large tier boundary (default 500,000). The column
has a `server_default` of `500000.00` in migration `0032` so
pre-existing rows survive the migration without a backfill.

The `server_default` also masks a bug: if `create_product` builds a
`LoanProduct(...)` and forgets `approval_threshold`, the row commits
successfully with 500,000 and no error appears anywhere. Same for
`update_product` — omitting the assignment leaves the old value in
place. Both are silent in every way except a test that submits a
non-default value and asserts the non-default value lands on the row.

`test_create_commits` and `test_edit_updates_row` in
`tests/integration/test_loan_products.py` do exactly that. If either
fails with `got 500000.00`, the assertion is doing its job — do not
weaken the test, fix the forwarding.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.loans.models import LoanProduct


def list_products(*, active_only: bool = False):
    q = db.session.query(LoanProduct)
    if active_only:
        q = q.filter(LoanProduct.active.is_(True))
    return q.order_by(LoanProduct.code).all()


def get_by_code(code: str) -> LoanProduct | None:
    return db.session.query(LoanProduct).filter(LoanProduct.code == code).first()


def create_product(form) -> LoanProduct:
    product = LoanProduct(
        tenant_id=get_tenant_id(),
        code=form.code.data.strip(),
        name=form.name.data.strip(),
        interest_method=form.interest_method.data,
        interest_rate=form.interest_rate.data,
        min_amount=form.min_amount.data,
        max_amount=form.max_amount.data,
        min_term_months=form.min_term_months.data,
        max_term_months=form.max_term_months.data,
        max_savings_multiple=form.max_savings_multiple.data,
        requires_guarantors=form.requires_guarantors.data or 0,
        penalty_rate_per_day=form.penalty_rate_per_day.data or None,
        schedule_frequency=form.schedule_frequency.data,
        approval_threshold=form.approval_threshold.data,
        active=form.active.data,
    )
    db.session.add(product)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError(f"Product code {form.code.data!r} already exists") from exc
    return product


def update_product(product: LoanProduct, form) -> LoanProduct:
    product.name = form.name.data.strip()
    product.interest_method = form.interest_method.data
    product.interest_rate = form.interest_rate.data
    product.min_amount = form.min_amount.data
    product.max_amount = form.max_amount.data
    product.min_term_months = form.min_term_months.data
    product.max_term_months = form.max_term_months.data
    product.max_savings_multiple = form.max_savings_multiple.data
    product.requires_guarantors = form.requires_guarantors.data or 0
    product.penalty_rate_per_day = form.penalty_rate_per_day.data or None
    product.schedule_frequency = form.schedule_frequency.data
    product.approval_threshold = form.approval_threshold.data
    product.active = form.active.data
    db.session.commit()
    return product
