"""Unit tests for loan_product_service.

Runs against the test DB. Uses `use_tenant` (from conftest) so the
`after_begin` listener re-applies the RLS GUC on every new
transaction — the same pattern the Phase 3 unit tests rely on. A
manual `SET LOCAL` would work for the first commit and fail for
subsequent ones, because the GUC is transaction-scoped.

Enum and range constraints are also tested against the DB CHECKs
(not just the form), because a service-layer code path that does
not go through the form (seed functions, imports, future APIs)
must still be safe.

`_form` builds a `SimpleNamespace` fake that mirrors every field
`LoanProductForm` exposes. When the form gains a field the service
reads, `_form` must gain it too — otherwise every test that calls
`product_service.create_product` or `update_product` fails on the
new attribute. That is deliberate: a `getattr(form, "<new>", None)`
in the service would let the tests pass while the real form
silently dropped the field, which is exactly the class of bug that
`approval_threshold` exhibited in Phase 4 Part 3.
"""

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanProduct
from app.tenants.loans.services import product_service

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _form(**overrides):
    """Build a lightweight form object with `.data` attributes.

    The service reads `form.<field>.data`; SimpleNamespace gives us
    that without instantiating WTForms and worrying about CSRF or
    `validate_on_submit()`. Every field the service reads must be in
    `defaults` — the helper deliberately does not fall back, because
    the whole point is that the test surface mirrors the real form.
    """
    defaults = {
        "code": "UNIT-" + uuid4().hex[:6],
        "name": "Unit Test Product",
        "interest_method": "flat",
        "interest_rate": Decimal("2.5"),
        "min_amount": Decimal("1000"),
        "max_amount": Decimal("100000"),
        "min_term_months": 1,
        "max_term_months": 12,
        "max_savings_multiple": Decimal("3.0"),
        "requires_guarantors": 0,
        "penalty_rate_per_day": Decimal("0.5"),
        "schedule_frequency": "monthly",
        "active": True,
        # ADR-0032 §D1 — required by LoanProductForm and read by
        # product_service.create_product / update_product.
        "approval_threshold": Decimal("500000.00"),
    }
    defaults.update(overrides)
    return SimpleNamespace(**{k: SimpleNamespace(data=v) for k, v in defaults.items()})


def _insert_raw(tenant, **overrides):
    """Insert a LoanProduct bypassing the form and the service.

    Used to verify the DB CHECK constraints fire — the service only
    guards what it can see, and the schema is the final gate.
    Caller must be inside a `use_tenant` block.
    """
    defaults = {
        "tenant_id": tenant["id"],
        "code": "RAW-" + uuid4().hex[:6],
        "name": "Raw",
        "interest_method": "flat",
        "interest_rate": Decimal("2.5"),
        "min_amount": Decimal("1000"),
        "max_amount": Decimal("100000"),
        "min_term_months": 1,
        "max_term_months": 12,
        "max_savings_multiple": Decimal("3.0"),
        "requires_guarantors": 0,
        "schedule_frequency": "monthly",
        "active": True,
    }
    defaults.update(overrides)
    p = LoanProduct(**defaults)
    db.session.add(p)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise
    return p.id


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_product_persists(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            form = _form()
            p = product_service.create_product(form)
            assert p.id is not None
            assert p.tenant_id == tenant["id"]
            assert p.code == form.code.data
            assert p.name == form.name.data


def test_create_product_approval_threshold_round_trips(app, tenant):
    """ADR-0032 §D1 — `approval_threshold` must flow form → service → row.

    The DB `server_default` of 500,000 (migration 0032) masks a
    missing `approval_threshold=...` in `create_product`: the row
    commits with 500,000 either way. The submitted value here is
    non-default so the two outcomes are distinguishable. Mirrors the
    integration-level check in `test_loan_products.py::test_create_commits`.
    """
    with app.app_context():
        with use_tenant(tenant):
            form = _form(
                code="THRESH-" + uuid4().hex[:6],
                approval_threshold=Decimal("250000.00"),
            )
            p = product_service.create_product(form)
            assert Decimal(p.approval_threshold) == Decimal("250000.00"), (
                f"approval_threshold was not forwarded from the form "
                f"(got {p.approval_threshold!r}). The server_default "
                f"masks this at the DB layer; this unit test does not."
            )


def test_create_product_duplicate_code_raises(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            form = _form(code="DUP-001")
            first = product_service.create_product(form)
            assert first.id is not None

            with pytest.raises(ValueError, match="already exists"):
                product_service.create_product(form)


def test_create_product_zero_penalty_stored_as_null(app, tenant):
    """`Decimal('0') or None` -> None, so a zero penalty lands as NULL.

    This is deliberate: a zero penalty is indistinguishable from "no
    penalty configured". A SACCO that wants a zero penalty leaves the
    field blank; a SACCO that wants no penalty also leaves it blank.
    """
    with app.app_context():
        with use_tenant(tenant):
            form = _form(penalty_rate_per_day=Decimal("0"))
            p = product_service.create_product(form)
            assert p.penalty_rate_per_day is None


def test_create_product_schedule_frequency_bullet(app, tenant):
    """Bullet frequency is one of the four supported values.

    Bullet schedules matter for the lender-edition option (see
    docs/23_handoff.md §7.4) — the migration admits them from day
    one, and the service must not reject them.
    """
    with app.app_context():
        with use_tenant(tenant):
            form = _form(schedule_frequency="bullet")
            p = product_service.create_product(form)
            assert p.schedule_frequency == "bullet"


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def test_list_products_returns_only_this_tenant(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            product_service.create_product(_form(code="LIST-1"))
            product_service.create_product(_form(code="LIST-2"))

            all_products = product_service.list_products()
            codes = {p.code for p in all_products}
            assert {"LIST-1", "LIST-2"} <= codes
            # Every product must belong to the fixture tenant.
            for p in all_products:
                assert p.tenant_id == tenant["id"]


def test_list_products_active_only(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            product_service.create_product(_form(code="ACT-1", active=True))
            product_service.create_product(_form(code="ACT-2", active=False))

            active = product_service.list_products(active_only=True)
            codes = {p.code for p in active}
            assert "ACT-1" in codes
            assert "ACT-2" not in codes


def test_get_by_code_returns_product(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            form = _form(code="GET-BY-CODE")
            product_service.create_product(form)

            p = product_service.get_by_code("GET-BY-CODE")
            assert p is not None
            assert p.code == "GET-BY-CODE"


def test_get_by_code_returns_none_for_missing(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            assert product_service.get_by_code("DOES-NOT-EXIST") is None


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


def test_update_product_changes_fields(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            p = product_service.create_product(_form(code="UPD-1"))
            form = _form(
                code="UPD-1",  # code is identity — must stay
                name="Updated Name",
                interest_rate=Decimal("4.25"),
                max_amount=Decimal("500000"),
            )
            product_service.update_product(p, form)

            reread = product_service.get_by_code("UPD-1")
            assert reread.name == "Updated Name"
            assert reread.interest_rate == Decimal("4.250000")
            assert reread.max_amount == Decimal("500000")


def test_update_product_updates_approval_threshold(app, tenant):
    """ADR-0032 §D1 — `approval_threshold` must round-trip through update too.

    Symmetric to `test_create_product_approval_threshold_round_trips`.
    A regression in `update_product` (dropping the field) would leave
    the old value in place and look correct for any product already
    at the default 500,000 — the non-default input catches it.
    """
    with app.app_context():
        with use_tenant(tenant):
            p = product_service.create_product(_form(code="UPD-THRESH"))
            assert Decimal(p.approval_threshold) == Decimal("500000.00")

            form = _form(
                code="UPD-THRESH",
                approval_threshold=Decimal("150000.00"),
            )
            product_service.update_product(p, form)

            reread = product_service.get_by_code("UPD-THRESH")
            assert Decimal(reread.approval_threshold) == Decimal("150000.00")


def test_update_product_does_not_change_code(app, tenant):
    """Code is part of the unique key `(tenant_id, code)`. Even if a
    caller passes a different code in the form, the service preserves
    the original. This is deliberate — changing the code would break
    any product references that already exist downstream."""
    with app.app_context():
        with use_tenant(tenant):
            p = product_service.create_product(_form(code="ORIG-CODE"))
            form = _form(code="NEW-CODE")
            product_service.update_product(p, form)

            # Reread by original code
            assert product_service.get_by_code("ORIG-CODE") is not None
            # New code never lands
            assert product_service.get_by_code("NEW-CODE") is None


# ---------------------------------------------------------------------------
# DB CHECK constraints (the schema is the final gate)
# ---------------------------------------------------------------------------


def test_invalid_interest_method_rejected_by_db(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(IntegrityError):
                _insert_raw(tenant, interest_method="amortised_weird")


def test_invalid_schedule_frequency_rejected_by_db(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(IntegrityError):
                _insert_raw(tenant, schedule_frequency="fortnightly")


def test_min_amount_exceeds_max_rejected_by_db(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(IntegrityError):
                _insert_raw(
                    tenant,
                    min_amount=Decimal("500000"),
                    max_amount=Decimal("1000"),
                )


def test_min_term_exceeds_max_rejected_by_db(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(IntegrityError):
                _insert_raw(tenant, min_term_months=24, max_term_months=6)


def test_negative_guarantors_rejected_by_db(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(IntegrityError):
                _insert_raw(tenant, requires_guarantors=-1)
