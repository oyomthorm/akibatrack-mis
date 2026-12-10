"""HTTP smoke tests for the bank reconciliation UI (Phase 5 Part 2).

Exercises the full request stack (blueprint, permission gate, forms,
services) end-to-end via `http_client`, which is a `manager`-role
session. The `bank.reconcile` permission is granted to that role in
`app/core/security/rbac.py::_PHASE5_BANK_PERMISSIONS`.

The 403 case (a role without `bank.reconcile`) is covered by
`tests/integration/test_role_smoke.py`, not here.
"""

from __future__ import annotations

import io

from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.bank.models import (
    BankReconciliation,
    BankStatementImport,
    BankStatementLine,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _csv_bytes() -> bytes:
    rows = [
        ["2026-03-01", "Deposit", "R1", "0.00", "500.00", "1500.00"],
        ["2026-03-02", "Withdrawal", "R2", "200.00", "0.00", "1300.00"],
    ]
    buf = io.StringIO()
    buf.write("Date,Description,Reference,Debit,Credit,Balance\n")
    for r in rows:
        buf.write(",".join(r) + "\n")
    return buf.getvalue().encode("utf-8")


def _bank_account_id(app, tenant):
    """Return an active bank_account id for the tenant, creating one
    if none exists. Uses the tenant's seeded 1010 GL account.
    """
    with app.app_context():
        with use_tenant(tenant):
            row = db.session.execute(
                text(
                    "SELECT id FROM bank_accounts "
                    "WHERE tenant_id = :t AND active ORDER BY id LIMIT 1"
                ),
                {"t": tenant["id"]},
            ).first()
            if row is not None:
                return int(row[0])

            gl = db.session.execute(
                text("SELECT id FROM gl_accounts " "WHERE tenant_id = :t AND code = '1010'"),
                {"t": tenant["id"]},
            ).scalar()
            new_id = db.session.execute(
                text(
                    """
                    INSERT INTO bank_accounts
                      (tenant_id, bank_name, account_name, account_number,
                       account_type, currency, gl_account_id,
                       opening_balance, opening_balance_date,
                       current_balance, current_balance_date,
                       active, created_at, updated_at)
                    VALUES
                      (:t, 'Test Bank', 'Test', '00001',
                       'current', 'UGX', :gl,
                       0, CURRENT_DATE, 0, CURRENT_DATE,
                       true, now(), now())
                    RETURNING id
                    """
                ),
                {"t": tenant["id"], "gl": gl},
            ).scalar()
            db.session.commit()
            return int(new_id)


def _post_import(http_client, bank_id, body=None):
    """POST the standard CSV. Returns the response. Uses werkzeug's
    automatic multipart detection (a file tuple in `data`) rather
    than an explicit content_type — the explicit form needs a boundary
    that the test client doesn't add for you.
    """
    return http_client.post(
        "/bank/import",
        data={
            "bank_account_id": str(bank_id),
            "file": (io.BytesIO(body if body is not None else _csv_bytes()), "stmt.csv"),
        },
        follow_redirects=False,
    )


def _create_import(app, http_client, tenant):
    """POST an import and return the created import id. Asserts the
    POST redirected. Raises a clear failure if not — that failure
    mode means RBAC, form validation, or the importer regressed, all
    of which need visibility not a confusing 404 on a None id.
    """
    bank_id = _bank_account_id(app, tenant)
    resp = _post_import(http_client, bank_id)
    assert resp.status_code in (302, 303), (
        f"import POST failed — {resp.status_code}, expected redirect. " f"Body: {resp.data[:300]!r}"
    )
    with app.app_context():
        imp_id = db.session.query(BankStatementImport.id).scalar()
    assert imp_id is not None, (
        "no BankStatementImport row was created — the import POST "
        "redirected but the service didn't persist. Check "
        "importer_service.import_csv and the route's commit."
    )
    return bank_id, imp_id


# ---------------------------------------------------------------------------
# Read-only pages
# ---------------------------------------------------------------------------


def test_index_renders(app, http_client, tenant):
    resp = http_client.get("/bank/")
    assert resp.status_code == 200
    assert b"Bank reconciliation" in resp.data


def test_import_page_renders(app, http_client, tenant):
    _bank_account_id(app, tenant)  # ensure a dropdown choice exists
    resp = http_client.get("/bank/import")
    assert resp.status_code == 200
    assert b'name="file"' in resp.data
    assert b'name="bank_account_id"' in resp.data


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def test_import_post_creates_import_and_redirects(app, http_client, tenant):
    bank_id, imp_id = _create_import(app, http_client, tenant)
    with app.app_context():
        imp = db.session.get(BankStatementImport, imp_id)
        assert imp is not None
        assert imp.line_count == 2
        assert imp.status == "imported"


def test_import_post_rejects_duplicate(app, http_client, tenant):
    bank_id = _bank_account_id(app, tenant)
    body = _csv_bytes()

    r1 = _post_import(http_client, bank_id, body)
    assert r1.status_code in (
        302,
        303,
    ), f"first import failed — {r1.status_code}. Body: {r1.data[:300]!r}"

    # Second upload — same bytes → BankImportError("duplicate_file").
    # The route catches and re-renders the form (200), not a redirect.
    r2 = _post_import(http_client, bank_id, body)
    assert r2.status_code == 200, (
        f"duplicate import returned {r2.status_code}, expected 200 "
        f"(re-render with flash). Body: {r2.data[:300]!r}"
    )
    assert b"duplicate_file" in r2.data, (
        "expected the flash to name `duplicate_file`, got: " f"{r2.data[:500]!r}"
    )


# ---------------------------------------------------------------------------
# Detail page
# ---------------------------------------------------------------------------


def test_detail_page_renders_lines(app, http_client, tenant):
    bank_id = _bank_account_id(app, tenant)
    resp = http_client.post(
        "/bank/import",
        data={
            "bank_account_id": str(bank_id),
            "file": (io.BytesIO(_csv_bytes()), "stmt.csv"),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200, (
        f"import+detail chain failed — {resp.status_code}. " f"Body: {resp.data[:300]!r}"
    )
    assert b"Deposit" in resp.data
    assert b"Withdrawal" in resp.data
    assert b"Auto-match" in resp.data


# ---------------------------------------------------------------------------
# Auto-match + finalise
# ---------------------------------------------------------------------------


def test_auto_match_post_redirects_and_updates_db(app, http_client, tenant):
    _bank_id, imp_id = _create_import(app, http_client, tenant)

    resp = http_client.post(f"/bank/imports/{imp_id}/auto-match", follow_redirects=False)
    assert resp.status_code in (302, 303), (
        f"auto-match POST failed — {resp.status_code}. " f"Body: {resp.data[:300]!r}"
    )

    with app.app_context():
        unmatched = (
            db.session.query(BankStatementLine)
            .filter_by(import_id=imp_id, match_status="unmatched")
            .count()
        )
        # No matching journal entries exist in this test, so both
        # statement lines stay unmatched.
        assert unmatched == 2, (
            f"expected 2 unmatched lines, got {unmatched}. "
            f"auto_match may have matched an unrelated entry."
        )


def test_finalise_creates_reconciliation(app, http_client, tenant):
    _bank_id, imp_id = _create_import(app, http_client, tenant)

    resp = http_client.post(f"/bank/imports/{imp_id}/finalise", follow_redirects=False)
    assert resp.status_code in (302, 303), (
        f"finalise POST failed — {resp.status_code}. " f"Body: {resp.data[:300]!r}"
    )

    with app.app_context():
        rec = db.session.query(BankReconciliation).one()
        # CSV closing = 1300; GL has no bank activity on 1010 in this
        # test, so gl_closing = 0. difference = 1300. Status = in_progress.
        assert rec.statement_closing_balance == 1300
        assert rec.difference != 0
        assert rec.status == "in_progress"
