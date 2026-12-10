"""Service-level tests for the general ledger (ADR-0028).

Exercises `GLService.post()` and `GLService.reverse()` against a
live database. No HTTP client. Uses a small app context.

Test hygiene
------------
The autouse `_clean` fixture wipes the journal tables and prunes any
extra `gl_accounts` rows before and after each test. It uses a **raw
DBAPI connection** obtained from `db.engine.raw_connection()` — not
the SQLAlchemy session.

The `gl_accounts` prune is a safety net. Test fixtures in this file
(via the `tb` fixture) can add codes on top of the base chart; without
cleanup, those additions persist for every downstream test file, and
any module that walks the full chart (e.g. the reports module's
balance-sheet guard) trips on the extras. `DEFAULT_GL_ACCOUNTS` is
the pristine baseline; anything else is a test-seeded row.

The SQLAlchemy `before_cursor_execute` listener that issues
`SET LOCAL app.is_platform_admin` before each statement is an Engine
event. It does not fire on raw cursors. This matters: on a SQLAlchemy
session, the listener would reset the RLS flag from the contextvar
between a standalone `SET LOCAL` and the following `DELETE`. When
the contextvar read is unreliable (which happens after a test that
opened nested app contexts), the listener's reset would leave the
DELETE RLS-filtered to zero rows and the wipe would silently no-op.

Raw cursors sidestep the listener entirely. See the companion
fixture in `test_trial_balance.py` for the same pattern.
"""

from __future__ import annotations

import contextlib
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_tenant,
    set_tenant,
)
from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.accounting.services.gl_service import (
    GLError,
    GLService,
)

# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean(app, db_session):
    """Wipe the journal tables and prune extra GL accounts.

    Uses a raw DBAPI connection from ``db.engine.raw_connection()``.
    The SQLAlchemy ``before_cursor_execute`` listener does not fire
    on raw cursors, so the ``SET LOCAL`` we issue here cannot be
    overridden between statements. The whole wipe runs in one
    transaction on one connection.
    """

    def _wipe():
        # Roll back any in-flight session transaction so the
        # subsequent raw connection gets a clean pool slot.
        with contextlib.suppress(Exception):
            db_session.rollback()

        conn = None
        try:
            conn = db.engine.raw_connection()
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                cur.execute("SET LOCAL app.current_tenant = ''")
                cur.execute(
                    "UPDATE journal_entries "
                    "SET reversed_by_entry_id = NULL, "
                    "    reversal_reason = NULL"
                )
                cur.execute("DELETE FROM journal_lines")
                cur.execute("DELETE FROM journal_entries")
                # Safety net: delete any gl_accounts rows seeded by a
                # test fixture on top of the base chart. Without this,
                # a fixture that adds an extra code (e.g. a second
                # equity line) leaves the row behind for downstream
                # test files, and any module that walks the full chart
                # trips on the extra.
                base_codes = [code for code, _, _ in DEFAULT_GL_ACCOUNTS]
                codes_sql = ",".join(["%s"] * len(base_codes))
                cur.execute(
                    f"DELETE FROM gl_accounts " f"WHERE code NOT IN ({codes_sql})",
                    base_codes,
                )
                # Reset to a safe default before returning the
                # connection to the pool.
                cur.execute("SET LOCAL app.is_platform_admin = 'false'")
                conn.commit()
            finally:
                with contextlib.suppress(Exception):
                    cur.close()
        except Exception as exc:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.rollback()
            import sys

            print(
                f"[_clean] wipe failed: {exc}",
                file=sys.stderr,
            )
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()

    _wipe()
    yield
    _wipe()


@pytest.fixture
def tb(app, db_session, tenant):
    """Ensure the tenant has the GL codes the tests use.

    Runs inside the app context that ``db_session`` provides. Seeds
    any account codes the tests reference that are not already on
    the tenant's chart. In practice the base chart has every code
    the tests use, so this fixture adds nothing; the `existing`
    check keeps it honest if a future test needs a code the base
    chart doesn't provide.
    """
    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))

    required = {
        "1010": ("Cash on Hand", "asset"),
        "1020": ("Cash at Bank", "asset"),
        "2010": ("Member Savings", "liability"),
        "2020": ("Member Shares", "equity"),
        "4020": ("Fee Income", "income"),
        "4030": ("Cash Over", "income"),
        "5010": ("Interest Expense Savings", "expense"),
        "5030": ("Cash Short", "expense"),
    }

    existing = {
        a.code
        for a in (
            db.session.query(GLAccount)
            .filter(
                GLAccount.tenant_id == tenant["id"],
                GLAccount.code.in_(required.keys()),
            )
            .all()
        )
    }

    added = False
    for code, (name, typ) in required.items():
        if code not in existing:
            db.session.add(
                GLAccount(
                    tenant_id=tenant["id"],
                    code=code,
                    name=name,
                    type=typ,
                    active=True,
                )
            )
            added = True
    if added:
        db.session.commit()

    # Re-apply the tenant context after the commit — SET LOCAL is
    # transaction-scoped and the commit ended the transaction.
    db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))

    return {"tenant_id": tenant["id"]}


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------


def test_post_two_line_entry(db_session, tb):
    entry = GLService.post(
        source_kind="test.savings.deposit",
        source_id=1,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "150000.00"},
            {"code": "2010", "credit": "150000.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.commit()

    assert entry.id is not None
    assert entry.total_debit == Decimal("150000.00")
    assert entry.total_credit == Decimal("150000.00")
    assert len(entry.lines) == 2


def test_post_three_line_entry(db_session, tb):
    entry = GLService.post(
        source_kind="test.loan.disbursement",
        source_id=2,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100000.00"},
            {"code": "2020", "credit": "90000.00"},
            {"code": "4030", "credit": "10000.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.commit()

    assert len(entry.lines) == 3
    assert entry.total_debit == Decimal("100000.00")
    assert entry.total_credit == Decimal("100000.00")


def test_post_records_source(db_session, tb):
    entry = GLService.post(
        source_kind="test.savings.deposit",
        source_id=42,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "1.00"},
            {"code": "2010", "credit": "1.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.commit()
    assert entry.source_kind == "test.savings.deposit"
    assert entry.source_id == 42


def test_post_unknown_code_rejected(db_session, tb):
    with pytest.raises(GLError) as exc:
        GLService.post(
            source_kind="test.x",
            source_id=3,
            posting_date=date(2026, 10, 14),
            lines=[
                {"code": "9999", "debit": "100.00"},
                {"code": "2010", "credit": "100.00"},
            ],
            tenant_id=tb["tenant_id"],
        )
    assert exc.value.code == "unknown_account_code"
    assert "9999" in str(exc.value)


def test_post_unbalanced_rejected(db_session, tb):
    with pytest.raises(GLError) as exc:
        GLService.post(
            source_kind="test.x",
            source_id=4,
            posting_date=date(2026, 10, 14),
            lines=[
                {"code": "1010", "debit": "100.00"},
                {"code": "2010", "credit": "99.00"},
            ],
            tenant_id=tb["tenant_id"],
        )
    assert exc.value.code == "unbalanced_entry"


def test_post_does_not_commit(db_session, tb):
    """GLService.post() flushes but does not commit.

    A rollback after posting undoes the entry.
    """
    GLService.post(
        source_kind="test.rollback",
        source_id=5,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.rollback()

    count = db_session.query(JournalEntry).count()
    assert count == 0


# ---------------------------------------------------------------------------
# Reversal
# ---------------------------------------------------------------------------


def test_reverse_swaps_debits_and_credits(db_session, tb):
    original = GLService.post(
        source_kind="test.savings.deposit",
        source_id=10,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "50000.00"},
            {"code": "2010", "credit": "50000.00"},
        ],
        tenant_id=tb["tenant_id"],
    )

    reversal = GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="wrong account selected",
    )
    db_session.commit()

    assert reversal.id != original.id
    assert reversal.source_kind == "test.savings.deposit.reversal"
    assert reversal.total_debit == Decimal("50000.00")
    assert reversal.total_credit == Decimal("50000.00")

    by_code = {l.account.code: l for l in reversal.lines}
    assert by_code["1010"].credit == Decimal("50000.00")
    assert by_code["1010"].debit == Decimal("0.00")
    assert by_code["2010"].debit == Decimal("50000.00")
    assert by_code["2010"].credit == Decimal("0.00")


def test_reverse_sets_original_pointer(db_session, tb):
    original = GLService.post(
        source_kind="test.x",
        source_id=11,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )

    reversal = GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="test",
    )
    db_session.commit()

    refreshed = db_session.get(JournalEntry, original.id)
    assert refreshed.reversed_by_entry_id == reversal.id


def test_reverse_records_reason(db_session, tb):
    original = GLService.post(
        source_kind="test.x",
        source_id=12,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="typo in amount",
    )
    db_session.commit()

    refreshed = db_session.get(JournalEntry, original.id)
    assert refreshed.reversal_reason == "typo in amount"


def test_double_reverse_rejected(db_session, tb):
    original = GLService.post(
        source_kind="test.x",
        source_id=13,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="first",
    )
    with pytest.raises(GLError) as exc:
        GLService.reverse(
            entry=original,
            posting_date=date(2026, 10, 16),
            reason="second",
        )
    assert exc.value.code == "already_reversed"


def test_reverse_requires_reason(db_session, tb):
    original = GLService.post(
        source_kind="test.x",
        source_id=14,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    with pytest.raises(GLError) as exc:
        GLService.reverse(
            entry=original,
            posting_date=date(2026, 10, 15),
            reason="   ",
        )
    assert exc.value.code == "reason_required"


def test_reversal_is_itself_reversible(db_session, tb):
    """A reversal can be reversed. Same rules apply."""
    original = GLService.post(
        source_kind="test.x",
        source_id=15,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    reversal = GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="first",
    )
    re_reversal = GLService.reverse(
        entry=reversal,
        posting_date=date(2026, 10, 16),
        reason="second",
    )
    db_session.commit()

    assert re_reversal.source_kind == "test.x.reversal.reversal"
    by_code = {l.account.code: l for l in re_reversal.lines}
    # Re-reversal of the reversal restores the original direction.
    assert by_code["1010"].debit == Decimal("100.00")
    assert by_code["2010"].credit == Decimal("100.00")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def test_post_writes_audit_rows(db_session, tb):
    from app.tenants.audit.models import AuditLog

    GLService.post(
        source_kind="test.audit",
        source_id=99,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "1000.00"},
            {"code": "2010", "credit": "1000.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.commit()

    entry_rows = db_session.query(AuditLog).filter(AuditLog.entity == "journal_entries").count()
    line_rows = db_session.query(AuditLog).filter(AuditLog.entity == "journal_lines").count()
    assert entry_rows >= 1
    assert line_rows >= 2


# ---------------------------------------------------------------------------
# RLS
# ---------------------------------------------------------------------------


def test_cross_tenant_isolation(app, tenant, tb, db_session):
    """An entry created for one tenant is invisible from another.

    Provisioning a second tenant and switching to its context does
    not require nested app contexts. The service call and the
    tenant switch both run in the outer context that ``db_session``
    provides.
    """
    import uuid

    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    # Create an entry under our tenant.
    GLService.post(
        source_kind="test.isolation",
        source_id=100,
        posting_date=date(2026, 10, 14),
        lines=[
            {"code": "1010", "debit": "500.00"},
            {"code": "2010", "credit": "500.00"},
        ],
        tenant_id=tb["tenant_id"],
    )
    db_session.commit()

    # Provision a second tenant with a unique slug.
    other, _ = ProvisioningService.create(
        slug=f"other-gl-{uuid.uuid4().hex[:8]}",
        name="Other GL SACCO",
        edition="sacco",
        admin_email="admin@other-gl.ug",
        admin_password="strong-password-1",
    )
    other_id = other.id

    # Dispose the current session so no identity-map or RLS state
    # leaks across the tenant switch.
    db_session.remove()

    # Switch to the second tenant.
    t = db.session.get(Tenant, other_id)
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
    entries = db.session.query(JournalEntry).all()
    assert entries == []
    clear_tenant()
