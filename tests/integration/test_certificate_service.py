"""Integration tests for the share certificate service (Part 6b).

Follows the fixture conventions of the dividend and shares tests.
The certificate service is a pure read; no rows are written.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
)

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import Member
from app.tenants.organization.models import Branch
from app.tenants.shares.models import (
    ShareAccount,
    ShareProduct,
    ShareTransaction,
)
from app.tenants.shares.services import account_service
from app.tenants.shares.services.certificate_service import (
    CertificateError,
    certificate_context,
)

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_certificates(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM share_transactions",
                    "DELETE FROM share_accounts",
                    "DELETE FROM share_products",
                    "DELETE FROM member_documents",
                    "DELETE FROM beneficiaries",
                    "DELETE FROM next_of_kin",
                    "DELETE FROM members",
                ):
                    cur.execute(stmt)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        finally:
            conn.close()
        clear_all()

    _wipe()
    yield
    _wipe()


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


# ---------------------------------------------------------------------------
# Column-filling helper (same shape as the dividend tests)
# ---------------------------------------------------------------------------


def _fill_required(model, base: dict) -> dict:
    table = model.__table__
    kwargs = dict(base)
    now = datetime.now(UTC)
    for col in table.columns:
        if col.name in kwargs or col.primary_key:
            continue
        if col.nullable or col.server_default is not None:
            continue
        if col.default is not None:
            continue
        if col.foreign_keys:
            continue
        t = col.type
        if isinstance(t, String):
            n = getattr(t, "length", None) or 8
            kwargs[col.name] = "X" * min(n, 8)
        elif isinstance(t, Text):
            kwargs[col.name] = ""
        elif isinstance(t, Integer):
            kwargs[col.name] = 0
        elif isinstance(t, Numeric):
            kwargs[col.name] = Decimal("0")
        elif isinstance(t, Boolean):
            kwargs[col.name] = False
        elif isinstance(t, DateTime):
            kwargs[col.name] = now
        elif isinstance(t, Date):
            kwargs[col.name] = now.date()
        elif isinstance(t, LargeBinary):
            kwargs[col.name] = b""
    return kwargs


# ---------------------------------------------------------------------------
# Setup helpers
# ---------------------------------------------------------------------------


def _ensure_branch(tenant_id: int) -> Branch:
    b = Branch.query.filter_by(tenant_id=tenant_id).first()
    if b is not None:
        return b
    base = {"tenant_id": tenant_id}
    for name in ("code", "branch_code"):
        if name in Branch.__table__.columns:
            base[name] = "MAIN"
            break
    for name in ("name", "branch_name"):
        if name in Branch.__table__.columns:
            base[name] = "Main Branch"
            break
    b = Branch(**_fill_required(Branch, base))
    db.session.add(b)
    db.session.flush()
    return b


def _make_member(tenant_id: int, number: str) -> Member:
    branch = _ensure_branch(tenant_id)
    base = {"tenant_id": tenant_id, "branch_id": branch.id}
    for name in (
        "member_no",
        "member_number",
        "membership_number",
        "number",
        "code",
    ):
        if name in Member.__table__.columns:
            base[name] = number
            break
    if "first_name" in Member.__table__.columns:
        base.setdefault("first_name", "Test")
    if "last_name" in Member.__table__.columns:
        base.setdefault("last_name", f"Member{number}")
    if "status" in Member.__table__.columns:
        base.setdefault("status", "active")
    m = Member(**_fill_required(Member, base))
    db.session.add(m)
    db.session.flush()
    return m


def _make_product(
    tenant_id: int,
    code: str = "ORD",
    minimum_shares: int = 5,
    active: bool = True,
) -> ShareProduct:
    p = ShareProduct(
        tenant_id=tenant_id,
        code=code,
        name=f"Product {code}",
        par_value=Decimal("10000.00"),
        minimum_shares=minimum_shares,
        active=active,
    )
    db.session.add(p)
    db.session.flush()
    return p


def _make_account_with_shares(
    tenant_id: int,
    shares: int,
    minimum_shares: int = 5,
    active: bool = True,
    member_no: str = "M001",
    code: str = "ORD",
) -> ShareAccount:
    product = _make_product(
        tenant_id,
        code=code,
        minimum_shares=minimum_shares,
        active=active,
    )
    m = _make_member(tenant_id, member_no)
    a = ShareAccount(
        tenant_id=tenant_id,
        member_id=m.id,
        product_id=product.id,
        shares_held=shares,
        opened_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db.session.add(a)
    db.session.flush()
    return a


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_certificate_at_exactly_the_minimum_succeeds(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=5,
            minimum_shares=5,
        )
        ctx = certificate_context(account=account)
        assert ctx["shares_held"] == 5
        assert ctx["product_code"] == "ORD"
        assert ctx["reference"] == f"SHR-{account.id:08d}"


def test_certificate_above_the_minimum_succeeds(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=20,
            minimum_shares=5,
        )
        ctx = certificate_context(account=account)
        assert ctx["shares_held"] == 20
        assert ctx["total_value"] == Decimal("200000.00")


def test_certificate_when_minimum_is_zero(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=1,
            minimum_shares=0,
        )
        ctx = certificate_context(account=account)
        assert ctx["shares_held"] == 1


def test_certificate_carries_member_and_tenant_fields(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
        )
        ctx = certificate_context(account=account)
        assert ctx["member_name"]
        assert ctx["member_number"]
        assert ctx["tenant_name"]
        assert ctx["issued_on"].__class__.__name__ == "date"


def test_total_value_is_par_times_shares(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=7,
            minimum_shares=1,
        )
        ctx = certificate_context(account=account)
        assert ctx["par_value"] == Decimal("10000.00")
        assert ctx["total_value"] == Decimal("70000.00")


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_zero_holding_refused(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=0,
            minimum_shares=5,
        )
        with pytest.raises(CertificateError) as ei:
            certificate_context(account=account)
        assert ei.value.code == "no_shares_held"


def test_zero_holding_with_zero_minimum_also_refused(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=0,
            minimum_shares=0,
        )
        with pytest.raises(CertificateError) as ei:
            certificate_context(account=account)
        assert ei.value.code == "no_shares_held"


def test_below_minimum_refused(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=2,
            minimum_shares=5,
        )
        with pytest.raises(CertificateError) as ei:
            certificate_context(account=account)
        assert ei.value.code == "below_share_minimum"


# ---------------------------------------------------------------------------
# Product state (ADR-0030 §D4)
# ---------------------------------------------------------------------------


def test_deactivated_product_does_not_gate_certificate(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
            active=False,
        )
        ctx = certificate_context(account=account)
        assert ctx["shares_held"] == 10


# ---------------------------------------------------------------------------
# Non-revocation (ADR-0026 §D12, ADR-0030 §D5)
# ---------------------------------------------------------------------------


def test_holding_dropped_below_minimum_refuses_new_certificate(
    tenant_model,
):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
        )
        # First request succeeds.
        ctx = certificate_context(account=account)
        assert ctx["shares_held"] == 10

        # Holding drops below the minimum via a redemption.
        account.shares_held = 2
        db.session.flush()

        # Second request is refused.
        with pytest.raises(CertificateError) as ei:
            certificate_context(account=account)
        assert ei.value.code == "below_share_minimum"


# ---------------------------------------------------------------------------
# Context shape
# ---------------------------------------------------------------------------


def test_reference_is_stable_across_reads(tenant_model):
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
        )
        ctx1 = certificate_context(account=account)
        ctx2 = certificate_context(account=account)
        assert ctx1["reference"] == ctx2["reference"]


def test_reference_differs_between_accounts(tenant_model):
    with tenant_context(tenant_model):
        a1 = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
            member_no="M001",
            code="ORD1",
        )
        a2 = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
            member_no="M002",
            code="ORD2",
        )
        ctx1 = certificate_context(account=a1)
        ctx2 = certificate_context(account=a2)
        assert ctx1["reference"] != ctx2["reference"]


def test_service_does_not_write_rows(tenant_model):
    """ADR-0030 §D2: certificate generation is a pure read."""
    with tenant_context(tenant_model):
        account = _make_account_with_shares(
            tenant_model.id,
            shares=10,
            minimum_shares=5,
        )
        before = db.session.execute(db.select(ShareAccount)).scalars().all()
        before_count = len(before)

        certificate_context(account=account)

        after = db.session.execute(db.select(ShareAccount)).scalars().all()
        assert len(after) == before_count
