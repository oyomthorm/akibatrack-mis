"""
Verify the audit log is hash-chained globally.

The chain is global, not per-tenant. This test walks every row in
`audit_log` and asserts that each row's `prev_hash` equals the
previous row's `row_hash`.

A broken chain indicates either:
  - a row was modified (tampering),
  - a row was deleted,
  - or the chain-building logic is wrong (which this test guards against).

Reading the full chain
----------------------
`audit_log` is not RLS-protected. Migration `0024_audit_log_no_rls`
dropped the policy because the hash chain is a global invariant and
RLS is a per-tenant boundary — the two were structurally at odds.
The read below is a plain session query; no platform-admin flag, no
`include_all_tenants` option, no raw connection.
"""

from itertools import pairwise

from sqlalchemy import text

from app.extensions import db


def _read_all_audit_rows():
    """Read every row in `audit_log`, in id order.

    `audit_log` is not RLS-protected (migration 0024), so a plain
    session query sees the full global chain. Returns a list of
    ``(id, prev_hash, row_hash)`` tuples.
    """
    return db.session.execute(
        text("SELECT id, prev_hash, row_hash FROM audit_log ORDER BY id")
    ).fetchall()


def test_audit_chain_hashes_link(app):
    with app.app_context():
        from tests.factories.tenant import make_tenant
        from tests.factories.user import make_user

        # `audit_log` accumulates across the test session (other
        # tests plant fabricated rows with genesis-shaped
        # `prev_hash`, and the conftest wipe does not clear this
        # table between tests — see conftest.py's comments). Scope
        # the read to the segment this test creates, plus a
        # boundary row so the link into the segment is still
        # checked. This keeps the test's intent — "the listener
        # produces a valid chain" — without asking it to validate
        # other tests' fakes. §2.6 option 2.
        head = db.session.execute(
            text("SELECT id, row_hash FROM audit_log " "ORDER BY id DESC LIMIT 1")
        ).fetchone()

        t = make_tenant(slug="audit")

        for i in range(3):
            make_user(t, username=f"auditor{i}")

        if head is None:
            # No prior rows: this test owns the whole chain from
            # genesis. Rare — the session-scoped `app` fixture
            # usually leaves rows behind.
            rows = _read_all_audit_rows()
            assert len(rows) >= 2, "expected at least two audit rows"

            first = rows[0]
            assert first[1] == "0" * 64, (
                f"first audit row has non-genesis prev_hash: " f"{first[1]!r}"
            )
        else:
            head_id, head_row_hash = head
            rows = db.session.execute(
                text(
                    "SELECT id, prev_hash, row_hash FROM audit_log "
                    "WHERE id > :head_id ORDER BY id"
                ),
                {"head_id": head_id},
            ).fetchall()

            assert len(rows) >= 2, (
                f"expected at least two audit rows after id={head_id}; " f"got {len(rows)}"
            )

            # The first row this test wrote must link back to the
            # last row the session already had. This is the boundary
            # check — without it, a listener bug that resets to
            # genesis after a gap would pass unnoticed.
            first_id, first_prev_hash, _first_row_hash = rows[0]
            assert first_prev_hash == head_row_hash, (
                f"chain link broken at boundary into id={first_id}: "
                f"prev_hash={first_prev_hash!r} "
                f"!= boundary row_hash={head_row_hash!r}"
            )

        # Every subsequent row's prev_hash must match the previous
        # row's row_hash.
        for prev, cur in pairwise(rows):
            prev_id, _prev_prev_hash, prev_row_hash = prev
            cur_id, cur_prev_hash, _cur_row_hash = cur
            assert cur_prev_hash == prev_row_hash, (
                f"hash chain broken between id={prev_id} and id={cur_id}: "
                f"cur.prev_hash={cur_prev_hash!r} "
                f"!= prev.row_hash={prev_row_hash!r}"
            )


def test_audit_writes_are_actually_produced(app):
    """Guard against the audit listener silently not firing.

    The chain test asserts links but not that new rows are being
    written. If the listener stopped firing, the chain would still be
    valid — just frozen. This test asserts the delta.

    The read is a plain query; `audit_log` is not RLS-protected.
    """
    from tests.factories.tenant import make_tenant

    with app.app_context():
        before = db.session.execute(text("SELECT COUNT(*) FROM audit_log")).scalar()

        # make_tenant writes to `tenants`, which is audited. Any other
        # write during provisioning (config, branches, GL accounts)
        # also lands in audit_log.
        make_tenant(slug="audit-writes-probe")

        after = db.session.execute(text("SELECT COUNT(*) FROM audit_log")).scalar()

        assert after > before, (
            f"Audit listener produced no rows during tenant provisioning. "
            f"before={before}, after={after}."
        )
