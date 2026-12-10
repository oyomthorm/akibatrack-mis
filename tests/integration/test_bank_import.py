"""Integration tests for bank statement import and reconciliation.

Phase 5 Part 2. Covers ADR-0042 §D2 (generic CSV detection + balance
continuity), the sha256 dedup invariant, and the pg_policy proof that
the three bank tables strictly isolate tenants.

Helpers below use the real schema confirmed on 2026-10-20:
  bank_accounts(tenant_id, bank_name, account_name, account_number,
                account_type, currency, gl_account_id, opening_balance,
                opening_balance_date, current_balance,
                current_balance_date, active, created_at, updated_at)
  journal_entries(tenant_id, posting_date, source_kind, source_id, ...)
  journal_lines(tenant_id, entry_id, account_id, debit, credit, ...)
  GLService.post(source_kind, source_id, posting_date, lines,
                 tenant_id, created_by_user_id=None)
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.bank.models import BankStatementLine
from app.tenants.bank.services import importer_service, reconciliation_service
from app.tenants.bank.services.importer_service import BankImportError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_csv(rows: list[list], headers: list[str]) -> bytes:
    buf = io.StringIO()
    buf.write(",".join(headers) + "\n")
    for row in rows:
        buf.write(",".join(str(v) for v in row) + "\n")
    return buf.getvalue().encode("utf-8")


def _bank_account_for(app, tenant_dict) -> dict:
    """Return {"id", "gl_account_id", "gl_account_code"}.

    Creates one if the tenant has none. The seeded chart has code
    '1010' (Cash at Bank); if the tenant is missing it, the test
    skips rather than failing — some fixture combinations delete GL.
    """
    with app.app_context():
        with use_tenant(tenant_dict):
            row = db.session.execute(
                text(
                    "SELECT ba.id, ba.gl_account_id, ga.code "
                    "FROM bank_accounts ba "
                    "JOIN gl_accounts ga ON ga.id = ba.gl_account_id "
                    "WHERE ba.tenant_id = :t ORDER BY ba.id LIMIT 1"
                ),
                {"t": tenant_dict["id"]},
            ).first()
            if row is not None:
                return {
                    "id": int(row[0]),
                    "gl_account_id": int(row[1]),
                    "gl_account_code": row[2],
                }

            gl = db.session.execute(
                text("SELECT id, code FROM gl_accounts " "WHERE tenant_id = :t AND code = '1010'"),
                {"t": tenant_dict["id"]},
            ).first()
            if gl is None:
                pytest.skip("tenant has no seeded 1010 GL account")
            gl_id, gl_code = gl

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
                      (:t, :bank, :aname, :acct,
                       'current', 'UGX', :gl,
                       0, CURRENT_DATE,
                       0, CURRENT_DATE,
                       true, now(), now())
                    RETURNING id
                    """
                ),
                {
                    "t": tenant_dict["id"],
                    "bank": "Test Bank Ltd",
                    "aname": "Test Account",
                    "acct": "0000000001",
                    "gl": gl_id,
                },
            ).scalar()
            db.session.commit()
            return {
                "id": int(new_id),
                "gl_account_id": int(gl_id),
                "gl_account_code": gl_code,
            }


def _post_bank_journal_entry(
    tenant_dict,
    gl_account_code: str,
    *,
    amount: Decimal,
    in_bank: bool,
    posted_on: date,
    source_kind: str = "test.bank_import",
    source_id: int = 1,
) -> int:
    """Post a two-sided journal entry that moves `amount` in/out of
    the bank GL account, dated `posted_on`. Returns the entry id.

    in_bank=True  → DR bank GL / CR 4000  (money came in)
    in_bank=False → CR bank GL / DR 4000  (money went out)
    """
    from app.tenants.accounting.services.gl_service import GLService

    with use_tenant(tenant_dict):
        other_code = "4000"
        if in_bank:
            lines = [
                {"code": gl_account_code, "debit": amount, "credit": Decimal("0")},
                {"code": other_code, "debit": Decimal("0"), "credit": amount},
            ]
        else:
            lines = [
                {"code": gl_account_code, "debit": Decimal("0"), "credit": amount},
                {"code": other_code, "debit": amount, "credit": Decimal("0")},
            ]
        entry = GLService.post(
            source_kind=source_kind,
            source_id=source_id,
            posting_date=posted_on,
            lines=lines,
            tenant_id=tenant_dict["id"],
            created_by_user_id=None,
        )
        db.session.commit()
        return entry.id


# ---------------------------------------------------------------------------
# Import: happy path
# ---------------------------------------------------------------------------


def test_import_csv_creates_lines(app, tenant):
    bank = _bank_account_for(app, tenant)
    # Row 1's balance_after implies opening = 1500 - 500 = 1000.
    # (The original CSV had credit=1000, balance_after=1000, which
    # implies opening = 0 — not the 1000 the "Opening deposit" label
    # suggests. The importer infers from balance_after, so the label
    # is a red herring. Changed here to match a real opening=1000.)
    csv_bytes = _make_csv(
        [
            ["2026-03-01", "Deposit", "REF001", "0.00", "500.00", "1500.00"],
            ["2026-03-02", "Withdrawal", "REF002", "200.00", "0.00", "1300.00"],
            ["2026-03-03", "Deposit", "REF003", "0.00", "100.00", "1400.00"],
        ],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )
    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="stmt.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()

            assert imp.id is not None
            assert imp.line_count == 3
            assert imp.status == "imported"
            assert imp.opening_balance == Decimal("1000.00")
            assert imp.closing_balance == Decimal("1400.00")

            lines = (
                db.session.query(BankStatementLine)
                .filter_by(import_id=imp.id)
                .order_by(BankStatementLine.line_number)
                .all()
            )
            assert len(lines) == 3
            assert lines[0].credit == Decimal("500.00")
            assert lines[1].debit == Decimal("200.00")
            assert lines[2].credit == Decimal("100.00")


# ---------------------------------------------------------------------------
# Import: dedup
# ---------------------------------------------------------------------------


def test_import_csv_dedup_on_sha256(app, tenant):
    bank = _bank_account_for(app, tenant)
    csv_bytes = _make_csv(
        [["2026-03-01", "Deposit", "R1", "0.00", "500.00", "500.00"]],
        ["Date", "Description", "Ref", "Debit", "Credit", "Balance"],
    )
    with app.app_context():
        with use_tenant(tenant):
            importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()

        with use_tenant(tenant):
            with pytest.raises(BankImportError) as exc:
                importer_service.import_csv(
                    tenant_id=tenant["id"],
                    bank_account_id=bank["id"],
                    filename="s.csv",
                    content_bytes=csv_bytes,
                )
            assert exc.value.code == "duplicate_file"


# ---------------------------------------------------------------------------
# Import: balance continuity
# ---------------------------------------------------------------------------


def test_import_csv_rejects_balance_discontinuity(app, tenant):
    """Row 2's balance_after does not follow from row 1's."""
    bank = _bank_account_for(app, tenant)
    csv_bytes = _make_csv(
        [
            # opening 1000; +500 → 1500, row says 1500 ✓
            ["2026-03-01", "In", "R1", "0.00", "500.00", "1500.00"],
            # 1500 - 200 = 1300, row says 1400 ✗
            ["2026-03-02", "Out", "R2", "200.00", "0.00", "1400.00"],
        ],
        ["Date", "Description", "Ref", "Debit", "Credit", "Balance"],
    )
    with app.app_context():
        with use_tenant(tenant):
            with pytest.raises(BankImportError) as exc:
                importer_service.import_csv(
                    tenant_id=tenant["id"],
                    bank_account_id=bank["id"],
                    filename="bad.csv",
                    content_bytes=csv_bytes,
                    opening_balance=Decimal("1000.00"),
                )
            assert exc.value.code == "balance_discontinuity"
            assert "row 2" in str(exc.value)


# ---------------------------------------------------------------------------
# Import: column-detection variants
# ---------------------------------------------------------------------------


def test_import_csv_detects_withdrawal_deposit_headers(app, tenant):
    """`Withdrawal` / `Deposit` are aliases for `Debit` / `Credit`."""
    bank = _bank_account_for(app, tenant)
    csv_bytes = _make_csv(
        [["2026-03-01", "Cash in", "R1", "0.00", "300.00"]],
        ["Date", "Narrative", "Reference", "Withdrawal", "Deposit"],
    )
    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            assert imp.line_count == 1
            assert imp.column_mapping["credit"] == "Deposit"
            assert imp.column_mapping["debit"] == "Withdrawal"


def test_import_csv_detects_single_amount_column(app, tenant):
    """A single signed `Amount` column splits into debit/credit."""
    bank = _bank_account_for(app, tenant)
    csv_bytes = _make_csv(
        [
            ["2026-03-01", "In", "R1", "500.00"],
            ["2026-03-02", "Out", "R2", "-200.00"],
        ],
        ["Date", "Description", "Reference", "Amount"],
    )
    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            lines = (
                db.session.query(BankStatementLine)
                .filter_by(import_id=imp.id)
                .order_by(BankStatementLine.line_number)
                .all()
            )
            assert lines[0].credit == Decimal("500.00")
            assert lines[0].debit == Decimal("0")
            assert lines[1].debit == Decimal("200.00")
            assert lines[1].credit == Decimal("0")


# ---------------------------------------------------------------------------
# RLS isolation — the pg_policy proof
# ---------------------------------------------------------------------------


def test_rls_isolation_between_tenants(app, tenant):
    """Two tenants upload identical CSV bytes; each sees only their
    own lines. This is the strict-RLS proof for ADR-0042 §D3."""
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        t_b, _ = ProvisioningService.create(
            slug="bank-rls-b",
            name="Bank RLS B",
            edition="sacco",
            admin_email="b@bank-rls-b.ug",
            admin_password="strong-password-2",
        )
        t_b_dict = {"id": t_b.id, "slug": t_b.slug, "name": t_b.name}

    bank_a = _bank_account_for(app, tenant)
    bank_b = _bank_account_for(app, t_b_dict)

    csv_bytes = _make_csv(
        [["2026-03-01", "Deposit", "R1", "0.00", "100.00", "100.00"]],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )

    with app.app_context():
        with use_tenant(tenant):
            imp_a = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank_a["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            a_id = imp_a.id

        with use_tenant(t_b_dict):
            imp_b = importer_service.import_csv(
                tenant_id=t_b_dict["id"],
                bank_account_id=bank_b["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            b_id = imp_b.id

        with use_tenant(tenant):
            assert (
                db.session.execute(
                    text("SELECT COUNT(*) FROM bank_statement_lines WHERE import_id = :i"),
                    {"i": a_id},
                ).scalar()
                == 1
            )
            assert (
                db.session.execute(
                    text("SELECT COUNT(*) FROM bank_statement_lines WHERE import_id = :i"),
                    {"i": b_id},
                ).scalar()
                == 0
            ), "RLS leak: A can see B's bank lines"

        with use_tenant(t_b_dict):
            assert (
                db.session.execute(
                    text("SELECT COUNT(*) FROM bank_statement_lines WHERE import_id = :i"),
                    {"i": b_id},
                ).scalar()
                == 1
            )
            assert (
                db.session.execute(
                    text("SELECT COUNT(*) FROM bank_statement_lines WHERE import_id = :i"),
                    {"i": a_id},
                ).scalar()
                == 0
            ), "RLS leak: B can see A's bank lines"


# ---------------------------------------------------------------------------
# Auto-match
# ---------------------------------------------------------------------------


def test_auto_match_single_candidate(app, tenant):
    bank = _bank_account_for(app, tenant)
    entry_id = _post_bank_journal_entry(
        tenant,
        bank["gl_account_code"],
        amount=Decimal("250.00"),
        in_bank=True,
        posted_on=date(2026, 3, 15),
    )

    csv_bytes = _make_csv(
        [["2026-03-15", "Customer payment", "R1", "0.00", "250.00", "250.00"]],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )

    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            result = reconciliation_service.auto_match(tenant["id"], imp.id)
            db.session.commit()

            assert result == {"matched": 1, "unmatched": 0}

            line = db.session.query(BankStatementLine).filter_by(import_id=imp.id).one()
            assert line.match_status == "auto_matched"
            assert line.matched_journal_entry_id == entry_id


def test_auto_match_date_tolerance(app, tenant):
    """Bank date and GL date can differ by ±1 day."""
    bank = _bank_account_for(app, tenant)
    _post_bank_journal_entry(
        tenant,
        bank["gl_account_code"],
        amount=Decimal("100.00"),
        in_bank=True,
        posted_on=date(2026, 3, 16),  # one day after the statement date
    )

    csv_bytes = _make_csv(
        [["2026-03-15", "Payment", "R1", "0.00", "100.00", "100.00"]],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )

    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            result = reconciliation_service.auto_match(tenant["id"], imp.id)
            db.session.commit()
            assert result["matched"] == 1


def test_auto_match_rejects_already_matched_entry(app, tenant):
    """One journal entry cannot match two statement lines."""
    bank = _bank_account_for(app, tenant)
    entry_id = _post_bank_journal_entry(
        tenant,
        bank["gl_account_code"],
        amount=Decimal("100.00"),
        in_bank=True,
        posted_on=date(2026, 3, 15),
    )

    csv_bytes = _make_csv(
        [
            ["2026-03-15", "Payment 1", "R1", "0.00", "100.00", "100.00"],
            ["2026-03-15", "Payment 2", "R2", "0.00", "100.00", "200.00"],
        ],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )

    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            result = reconciliation_service.auto_match(tenant["id"], imp.id)
            db.session.commit()
            assert result == {"matched": 1, "unmatched": 1}

            matched_line = (
                db.session.query(BankStatementLine)
                .filter_by(import_id=imp.id, match_status="auto_matched")
                .one()
            )
            assert matched_line.matched_journal_entry_id == entry_id


# ---------------------------------------------------------------------------
# Manual match and unmatch
# ---------------------------------------------------------------------------


def test_manual_match_then_unmatch(app, tenant):
    bank = _bank_account_for(app, tenant)
    entry_id = _post_bank_journal_entry(
        tenant,
        bank["gl_account_code"],
        amount=Decimal("75.00"),
        in_bank=True,
        posted_on=date(2026, 4, 1),
    )

    csv_bytes = _make_csv(
        [["2026-04-01", "Payment", "R1", "0.00", "75.00", "75.00"]],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
    )

    with app.app_context():
        with use_tenant(tenant):
            imp = importer_service.import_csv(
                tenant_id=tenant["id"],
                bank_account_id=bank["id"],
                filename="s.csv",
                content_bytes=csv_bytes,
            )
            db.session.commit()
            line = db.session.query(BankStatementLine).filter_by(import_id=imp.id).one()

        with use_tenant(tenant):
            reconciliation_service.match_manually(tenant["id"], line.id, entry_id)
            db.session.commit()
            db.session.refresh(line)
            assert line.match_status == "manual_matched"
            assert line.matched_journal_entry_id == entry_id

        with use_tenant(tenant):
            reconciliation_service.unmatch(tenant["id"], line.id)
            db.session.commit()
            db.session.refresh(line)
            assert line.match_status == "unmatched"
            assert line.matched_journal_entry_id is None
