"""Integration tests for the trial balance (Phase 3, ADR-0028).

Exercises `TrialBalanceService.compute()` against a live database.
No HTTP client; the viewer is a thin template over the service.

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
fixture in `test_gl_entries.py` for the same pattern.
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
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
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
                # test fixture on top of the base chart.
                base_codes = [code for code, _, _ in DEFAULT_GL_ACCOUNTS]
                codes_sql = ",".join(["%s"] * len(base_codes))
                cur.execute(
                    f"DELETE FROM gl_accounts " f"WHERE code NOT IN ({codes_sql})",
                    base_codes,
                )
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


def _post(tb, lines, when=None, source_id=1):
    """Post a journal entry and commit. Returns the entry."""
    entry = GLService.post(
        source_kind="test.trial_balance",
        source_id=source_id,
        posting_date=when or date(2026, 10, 14),
        lines=lines,
        tenant_id=tb["tenant_id"],
    )
    db.session.commit()
    return entry


# ---------------------------------------------------------------------------
# Empty
# ---------------------------------------------------------------------------


def test_empty_trial_balance(db_session, tb):
    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    assert tb_result["lines"] == []
    assert tb_result["total_debit"] == Decimal("0.00")
    assert tb_result["total_credit"] == Decimal("0.00")
    assert tb_result["balanced"] is True


def test_empty_with_include_zero(db_session, tb):
    """With `include_zero`, the chart of accounts appears with zero
    balances."""
    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
        include_zero=True,
    )
    codes = {l["code"] for l in tb_result["lines"]}
    assert "1010" in codes
    assert "2010" in codes
    assert all(l["debit"] == 0 for l in tb_result["lines"])
    assert all(l["credit"] == 0 for l in tb_result["lines"])
    assert tb_result["balanced"] is True


# ---------------------------------------------------------------------------
# After posting
# ---------------------------------------------------------------------------


def test_trial_balance_after_one_posting(db_session, tb):
    _post(
        tb,
        [
            {"code": "1010", "debit": "150000.00"},
            {"code": "2010", "credit": "150000.00"},
        ],
    )

    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    by_code = {l["code"]: l for l in tb_result["lines"]}

    assert by_code["1010"]["debit"] == Decimal("150000.00")
    assert by_code["1010"]["credit"] == Decimal("0.00")
    assert by_code["2010"]["debit"] == Decimal("0.00")
    assert by_code["2010"]["credit"] == Decimal("150000.00")

    assert tb_result["balanced"] is True


def test_balances_after_multiple_postings(db_session, tb):
    _post(
        tb,
        [
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        source_id=1,
    )
    _post(
        tb,
        [
            {"code": "1010", "debit": "200.00"},
            {"code": "2010", "credit": "200.00"},
        ],
        source_id=2,
    )
    _post(
        tb,
        [
            {"code": "1010", "debit": "300.00"},
            {"code": "2010", "credit": "300.00"},
        ],
        source_id=3,
    )

    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    by_code = {l["code"]: l for l in tb_result["lines"]}
    assert by_code["1010"]["debit"] == Decimal("600.00")
    assert by_code["2010"]["credit"] == Decimal("600.00")
    assert tb_result["balanced"] is True


def test_multi_line_entry_shows_on_all_accounts(db_session, tb):
    _post(
        tb,
        [
            {"code": "1010", "debit": "100.00"},
            {"code": "2020", "credit": "60.00"},
            {"code": "4030", "credit": "40.00"},
        ],
    )
    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    by_code = {l["code"]: l for l in tb_result["lines"]}
    assert by_code["1010"]["debit"] == Decimal("100.00")
    assert by_code["2020"]["credit"] == Decimal("60.00")
    assert by_code["4030"]["credit"] == Decimal("40.00")
    assert tb_result["balanced"] is True


# ---------------------------------------------------------------------------
# Date filtering
# ---------------------------------------------------------------------------


def test_as_of_excludes_later_postings(db_session, tb):
    _post(
        tb,
        [
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        when=date(2026, 10, 10),
    )
    _post(
        tb,
        [
            {"code": "1010", "debit": "50.00"},
            {"code": "2010", "credit": "50.00"},
        ],
        when=date(2026, 10, 20),
        source_id=2,
    )

    early = TrialBalanceService.compute(as_of=date(2026, 10, 15))
    by_code = {l["code"]: l for l in early["lines"]}
    assert by_code["1010"]["debit"] == Decimal("100.00")

    late = TrialBalanceService.compute(as_of=date(2026, 10, 25))
    by_code = {l["code"]: l for l in late["lines"]}
    assert by_code["1010"]["debit"] == Decimal("150.00")


def test_as_of_includes_same_day(db_session, tb):
    _post(
        tb,
        [
            {"code": "1010", "debit": "100.00"},
            {"code": "2010", "credit": "100.00"},
        ],
        when=date(2026, 10, 15),
    )

    tb_result = TrialBalanceService.compute(as_of=date(2026, 10, 15))
    assert tb_result["total_debit"] == Decimal("100.00")


# ---------------------------------------------------------------------------
# Reversal
# ---------------------------------------------------------------------------


def test_reversal_nets_to_zero(db_session, tb):
    original = _post(
        tb,
        [
            {"code": "1010", "debit": "500.00"},
            {"code": "2010", "credit": "500.00"},
        ],
    )

    GLService.reverse(
        entry=original,
        posting_date=date(2026, 10, 15),
        reason="test",
    )
    db_session.commit()

    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 20),
    )
    by_code = {l["code"]: l for l in tb_result["lines"]}
    assert by_code["1010"]["debit"] == Decimal("500.00")
    assert by_code["1010"]["credit"] == Decimal("500.00")
    assert by_code["1010"]["net"] == Decimal("0.00")
    assert tb_result["balanced"] is True


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


def test_lines_sorted_by_code(db_session, tb):
    _post(
        tb,
        [
            {"code": "2010", "debit": "100.00"},
            {"code": "1010", "credit": "100.00"},
        ],
    )
    tb_result = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    codes = [l["code"] for l in tb_result["lines"]]
    assert codes == sorted(codes)


# ---------------------------------------------------------------------------
# The exit criterion
# ---------------------------------------------------------------------------


def test_balanced_after_every_operation(db_session, tb):
    """The Phase 3 exit criterion, exercised directly.

    A sequence of representative postings. After each, the trial
    balance must be balanced.
    """
    sequence = [
        [
            {"code": "1010", "debit": "150000.00"},
            {"code": "2010", "credit": "150000.00"},
        ],
        [
            {"code": "2010", "debit": "50000.00"},
            {"code": "1010", "credit": "50000.00"},
        ],
        [
            {"code": "1010", "debit": "20000.00"},
            {"code": "2020", "credit": "20000.00"},
        ],
        [
            {"code": "5010", "debit": "1234.56"},
            {"code": "2010", "credit": "1234.56"},
        ],
        [
            {"code": "5030", "debit": "500.00"},
            {"code": "1010", "credit": "500.00"},
        ],
        [
            {"code": "1010", "debit": "300.00"},
            {"code": "4030", "credit": "300.00"},
        ],
    ]

    for i, lines in enumerate(sequence, start=1):
        _post(tb, lines, source_id=i)

        tb_result = TrialBalanceService.compute(
            as_of=date(2026, 10, 14),
        )
        assert tb_result["balanced"] is True, (
            f"after posting #{i}, trial balance is not balanced: "
            f"debit={tb_result['total_debit']} "
            f"credit={tb_result['total_credit']}"
        )
        assert tb_result["total_debit"] == tb_result["total_credit"]


# ---------------------------------------------------------------------------
# RLS
# ---------------------------------------------------------------------------


def test_trial_balance_is_tenant_scoped(
    app,
    tenant,
    tb,
    db_session,
):
    """A posting under tenant A is invisible from tenant B."""
    import uuid

    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    _post(
        tb,
        [
            {"code": "1010", "debit": "999.00"},
            {"code": "2010", "credit": "999.00"},
        ],
    )

    other, _ = ProvisioningService.create(
        slug=f"other-tb-{uuid.uuid4().hex[:8]}",
        name="Other TB SACCO",
        edition="sacco",
        admin_email="admin@other-tb.ug",
        admin_password="strong-password-1",
    )
    other_id = other.id

    db_session.remove()

    t = db.session.get(Tenant, other_id)
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
    other_tb = TrialBalanceService.compute(
        as_of=date(2026, 10, 14),
    )
    assert other_tb["lines"] == []
    clear_tenant()
