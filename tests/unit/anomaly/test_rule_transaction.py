"""Unit tests for transaction-category anomaly rules (ADR-0052 D8).

Two tests per rule (positive + negative). Uses the shared tenant +
db_session fixtures. Savings products are query-then-insert (handoff
section 8: seeded tables, not test data -- query existing, insert only
if none).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.anomaly.registry import get_rule

# Importing the rules module registers all four rules.
from app.core.anomaly.rules import transaction_rules
from app.core.anomaly.types import AlertContext

pytestmark = [pytest.mark.usefixtures("http_client")]


# ---------------------------------------------------------------------------
# Fixtures (helpers)
# ---------------------------------------------------------------------------


def _ensure_savings_product(db_session, tenant):
    from app.tenants.savings.models import SavingsProduct

    existing = db_session.query(SavingsProduct).filter_by(tenant_id=tenant["id"]).first()
    if existing is not None:
        return existing
    product = SavingsProduct(
        tenant_id=tenant["id"],
        code="TEST-SAV",
        name="Test Savings",
        interest_method="flat",
        interest_rate=Decimal("2.00"),
        minimum_balance=Decimal("0.00"),
        monthly_fee=Decimal("0.00"),
        active=True,
    )
    db_session.add(product)
    db_session.commit()
    return product


def _ensure_branch(db_session, tenant):
    from app.tenants.organization.models import Branch

    branch = db_session.query(Branch).filter_by(tenant_id=tenant["id"]).first()
    if branch is not None:
        return branch
    branch = Branch(tenant_id=tenant["id"], name="Main", code="MAIN")
    db_session.add(branch)
    db_session.commit()
    return branch


def _make_member(db_session, tenant, suffix="001"):
    from app.core.security.crypto import encrypt_sql
    from app.tenants.members.models import Member

    branch = _ensure_branch(db_session, tenant)
    member = Member(
        member_no=f"ANOM-{suffix}",
        first_name="Test",
        last_name="Member",
        nin_hash=f"ninhash-{suffix}",
        phone_enc=encrypt_sql("+256700000000"),
        phone_hash=f"phonehash-{suffix}",
        date_of_birth=datetime(1990, 1, 1).date(),
        gender="female",
        branch_id=branch.id,
        status="active",
        joined_at=datetime.now(UTC),
    )
    db_session.add(member)
    db_session.commit()
    return member


def _make_account(db_session, tenant, member, product):
    from app.tenants.savings.models import SavingsAccount

    acct = SavingsAccount(
        tenant_id=tenant["id"],
        member_id=member.id,
        product_id=product.id,
        account_no=f"SAV-{member.member_no}",
        balance=Decimal("0.00"),
        status="active",
        opened_at=datetime.now(UTC),
    )
    db_session.add(acct)
    db_session.commit()
    return acct


def _make_txn(db_session, tenant, account, amount, posted_at):
    from app.tenants.savings.models import SavingsTransaction

    txn = SavingsTransaction(
        tenant_id=tenant["id"],
        account_id=account.id,
        kind="deposit",
        amount=Decimal(str(amount)),
        balance_after=Decimal(str(amount)),
        posted_at=posted_at,
    )
    db_session.add(txn)
    db_session.commit()
    return txn


# ---------------------------------------------------------------------------
# tx.structuring_threshold
# ---------------------------------------------------------------------------


def test_structuring_threshold_positive(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "ST-POS")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    for i, amount in enumerate([490_000, 485_000, 495_000]):
        _make_txn(db_session, tenant, account, amount, now - timedelta(hours=i))

    rule = get_rule("tx.structuring_threshold")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={"account_id": account.id, "amount": "490000.00"},
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "tx.structuring_threshold"
    assert draft.severity == "P2"
    assert draft.entity_id == member.id


def test_structuring_threshold_negative(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "ST-NEG")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    for i, amount in enumerate([490_000, 485_000]):
        _make_txn(db_session, tenant, account, amount, now - timedelta(hours=i))

    rule = get_rule("tx.structuring_threshold")
    ctx = AlertContext(
        tenant_id=tenant["id"],
        payload={"account_id": account.id, "amount": "490000.00"},
    )
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# tx.rapid_succession
# ---------------------------------------------------------------------------


def test_rapid_succession_positive(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "RS-POS")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    # 5 transactions within 30 seconds
    for i in range(5):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=10_000,
            posted_at=now - timedelta(seconds=i * 5),
        )

    rule = get_rule("tx.rapid_succession")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "tx.rapid_succession"
    assert draft.entity_id == member.id


def test_rapid_succession_negative(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "RS-NEG")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    # 4 transactions within 30s - below threshold
    for i in range(4):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=10_000,
            posted_at=now - timedelta(seconds=i * 5),
        )

    rule = get_rule("tx.rapid_succession")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# tx.outlier_baseline
# ---------------------------------------------------------------------------


def test_outlier_baseline_positive(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "OB-POS")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    # 10 baseline transactions in the last 60 days at 100,000
    for i in range(10):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=100_000,
            posted_at=now - timedelta(days=60 - i * 5),
        )
    # One 24h transaction at 10x baseline
    _make_txn(db_session, tenant, account, amount=1_000_000, posted_at=now)

    rule = get_rule("tx.outlier_baseline")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "tx.outlier_baseline"
    assert draft.entity_id == member.id


def test_outlier_baseline_negative(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "OB-NEG")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    # 10 baseline transactions at 100,000
    for i in range(10):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=100_000,
            posted_at=now - timedelta(days=60 - i * 5),
        )
    # 24h transaction at 3x baseline (below 5x)
    _make_txn(db_session, tenant, account, amount=300_000, posted_at=now)

    rule = get_rule("tx.outlier_baseline")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# tx.round_amount_burst
# ---------------------------------------------------------------------------


def test_round_amount_burst_positive(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "RB-POS")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # History: 10 non-round transactions in the last 30 days
    for i in range(10):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=123_456 + i,
            posted_at=now - timedelta(days=i + 1),
        )
    # Today: 3 round amounts
    for i, amount in enumerate([100_000, 500_000, 200_000]):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=amount,
            posted_at=today_start + timedelta(hours=i + 1),
        )

    rule = get_rule("tx.round_amount_burst")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "tx.round_amount_burst"
    assert draft.entity_id == member.id


def test_round_amount_burst_negative(db_session, tenant):
    product = _ensure_savings_product(db_session, tenant)
    member = _make_member(db_session, tenant, "RB-NEG")
    account = _make_account(db_session, tenant, member, product)

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # History: 10 non-round transactions
    for i in range(10):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=123_456 + i,
            posted_at=now - timedelta(days=i + 1),
        )
    # Today: only 2 round amounts
    for i, amount in enumerate([100_000, 500_000]):
        _make_txn(
            db_session,
            tenant,
            account,
            amount=amount,
            posted_at=today_start + timedelta(hours=i + 1),
        )

    rule = get_rule("tx.round_amount_burst")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    assert rule.fn(ctx) is None
