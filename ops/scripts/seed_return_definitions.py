"""Seed system-level ReturnDefinition rows from the verified gazette.

ADR-0046 D5 (seeding gate): refuse to seed until the Ugandan statutory
instrument (S.I. 51 of 2020, or its successor) has been transcribed into
docs/regulatory/umra-returns-source.md. The "Forms 1-7" schedule
circulating in vendor docs and consultancy blogs is KENYAN SASRA, not
UMRA, and must not be used.

The Schedule 4 "Forms 1-7" of S.I. 51 of 2020 (transcribed in
docs/regulatory/umra-returns-source.md) are legitimate and are what
SEED_ROWS below cites.

Two fail-closed guards, both active:
  1. SOURCE_PATH must exist (D5 gate)
  2. SEED_ROWS must be non-empty (empty data is worse than loud failure --
     an operator who runs this and sees "0 created" without error might
     assume success)

Both guards live in check_guards(), separated from main() so tests can
exercise them without needing the real gazette, and without spinning up
a Flask app.

Idempotent: matches on (tenant_id IS NULL, code, version) -- the compound
unique index migration 0053 already enforces. A schema-relevant change
per D4 append-only rule is a new SEED_ROWS entry with version+1, never
a mutation of an existing row.

Usage:
    python ops/scripts/seed_return_definitions.py

Exit codes:
    0 -- seeded successfully (or nothing to do)
    2 -- D5 gate: SOURCE_PATH missing
    3 -- empty SEED_ROWS
"""
import os
import sys
from datetime import date
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
os.chdir(_REPO_ROOT)
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_dotenv = _REPO_ROOT / ".env"
if _dotenv.exists():
    with open(_dotenv, "r", encoding="utf-8", newline=None) as f:
        for raw in f:
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v

from app import create_app
from app.extensions import db
from app.tenants.regulatory.models import ReturnDefinition


SOURCE_PATH = _REPO_ROOT / "docs" / "regulatory" / "umra-returns-source.md"
MONEYLENDER_SOURCE_PATH = (
    _REPO_ROOT / "docs" / "regulatory" / "moneylender-returns-source.md"
)

# Populate from SOURCE_PATH once D5 verification lands. Each entry MUST
# cite a section of the source file in a comment above it (that is how
# this script satisfies D5 without a runtime citation check).
#
# ADR-0046 D6 recommends for 1b (subject to D5):
#   - CAPITAL_ADEQUACY (monthly) -- pending gazette verification
#   - LIQUIDITY_STATEMENT (monthly) -- pending gazette verification
#
# Shape of each entry:
#     {
#         "code": str (<=40 chars, unique per version),
#         "name": str (<=200 chars),
#         "cadence": "monthly" | "quarterly" | "annual",
#         "applies_to": "sacco" | "vsla" | "both",
#         "active": bool,
#         "version": int (>=1),
#         "effective_from": date,
#     }
SEED_ROWS = [
    # ------------------------------------------------------------------
    # Return 1 -- Risk classification of assets and provisioning (Form 1).
    # Reg. 45 (obligation) + Reg. 53(1)(c) (quarterly window).
    # Form 1, Schedule 4, gazette p. 55.
    # See docs/regulatory/umra-returns-source.md section 2 return 1.
    # ------------------------------------------------------------------
    {
        "code": "sacco.risk_classification",
        "name": "Risk classification of assets and provisioning",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 2 -- Investment return (Form 2).
    # Reg. 51 (obligation) + Reg. 53(1)(d) (quarterly).
    # Form 2, Schedule 4, gazette p. 57.
    # ------------------------------------------------------------------
    {
        "code": "sacco.investment",
        "name": "Investment return",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 3 -- Capital adequacy return (Form 3).
    # Reg. 52(1) (monthly).
    # Form 3, Schedule 4, gazette p. 59.
    # ------------------------------------------------------------------
    {
        "code": "sacco.capital_adequacy",
        "name": "Capital adequacy return",
        "cadence": "monthly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 4 -- Liquidity statement return (Form 4).
    # Reg. 30(1) (obligation) + Reg. 52(1) (monthly).
    # Form 4, Schedule 4, gazette p. 61.
    # ------------------------------------------------------------------
    {
        "code": "sacco.liquidity",
        "name": "Liquidity statement return",
        "cadence": "monthly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 5 -- Statement of financial position (Form 5).
    # Reg. 53(1)(a) (quarterly).
    # Form 5, Schedule 4, gazette p. 63.
    # ------------------------------------------------------------------
    {
        "code": "sacco.balance_sheet",
        "name": "Statement of financial position",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 6 -- Statement of comprehensive income (Form 6).
    # Reg. 53(1)(b) (quarterly).
    # Form 6, Schedule 4, gazette p. 66.
    # ------------------------------------------------------------------
    {
        "code": "sacco.income_statement",
        "name": "Statement of comprehensive income",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 7 -- Other disclosures (Form 7).
    # Reg. 53(1)(e) (quarterly) + Reg. 56 (annual disclosure).
    # Form 7, Schedule 4, gazette p. 69.
    # ------------------------------------------------------------------
    {
        "code": "sacco.other_disclosures",
        "name": "Other disclosures",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 8 -- Statement of savings return.
    # Reg. 34(5) (monthly). No prescribed form.
    # See docs/regulatory/umra-returns-source.md ambiguity A3.
    # ------------------------------------------------------------------
    {
        "code": "sacco.savings_statement",
        "name": "Statement of savings return",
        "cadence": "monthly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 9 -- Quarter return on equity.
    # Reg. 28(1). No prescribed form.
    # Cadence set to quarterly; see ambiguities A2 and A8 for the
    # quarterly-vs-monthly reading of the due-date wording.
    # ------------------------------------------------------------------
    {
        "code": "sacco.equity_return",
        "name": "Quarter return on equity",
        "cadence": "quarterly",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return 10 -- Annual return (audited IFRS financial statements).
    # Reg. 54. No prescribed form.
    # ------------------------------------------------------------------
    {
        "code": "sacco.annual_financials",
        "name": "Annual return (audited IFRS financial statements)",
        "cadence": "annual",
        "applies_to": "sacco",
        "active": True,
        "version": 1,
        "filing_window_days": 150,
        "effective_from": date(2020, 3, 20),
    },
]


#: Moneylender return definitions (ADR-0053 D8).
#: Each row cites docs/regulatory/moneylender-returns-source.md --
#: the ADR-0053 D8 mirror of ADR-0046 D5's verification gate.
#: effective_from is set to 2020-03-20 to match the SACCO baseline;
#: revise if compliance confirms a moneylender-specific date.
MONEYLENDER_SEED_ROWS = [
    # ------------------------------------------------------------------
    # Return ML-1 -- Loan products and rates declaration (annual, 31 Dec).
    # Extracted from the uploaded FIA Declaration-form-LOAN-PRODUCTS-
    # AND-RATES.pdf. See docs/regulatory/moneylender-returns-source.md.
    # ------------------------------------------------------------------
    {
        "code": "ml.loan_products_rates",
        "name": "Loan products and rates declaration",
        "cadence": "annual",
        "applies_to": "moneylender",
        "active": True,
        "version": 1,
        "filing_window_days": 150,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return ML-2 -- Portfolio summary (monthly, last day).
    # ------------------------------------------------------------------
    {
        "code": "ml.portfolio_summary",
        "name": "Portfolio summary",
        "cadence": "monthly",
        "applies_to": "moneylender",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return ML-3 -- Interest income statement (monthly, last day).
    # ------------------------------------------------------------------
    {
        "code": "ml.interest_income",
        "name": "Interest income statement",
        "cadence": "monthly",
        "applies_to": "moneylender",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
    # ------------------------------------------------------------------
    # Return ML-4 -- Write-offs and recoveries (quarterly, 15th after
    # quarter = 15-day filing window from period-end).
    # ------------------------------------------------------------------
    {
        "code": "ml.write_offs",
        "name": "Write-offs and recoveries",
        "cadence": "quarterly",
        "applies_to": "moneylender",
        "active": True,
        "version": 1,
        "filing_window_days": 15,
        "effective_from": date(2020, 3, 20),
    },
]


def check_guards(
    source_path, rows,
    *, missing_rc=2, empty_rc=3, doc_label="ADR-0046 D5",
):
    """Return (ok, rc, message). Pure -- no I/O, no app context.

    rc: 0 = ok, missing_rc = missing source, empty_rc = empty rows.

    Default exit codes (2/3) are the SACCO gate (ADR-0046 D5). The
    moneylender gate (ADR-0053 D8) passes 4/5 to disambiguate which
    source doc is missing when both are checked from main().
    """
    if not Path(source_path).exists():
        return False, missing_rc, (
            f"Refusing to seed: {doc_label} requires a verified "
            f"transcription. Missing: {source_path}. "
            f"See docs/adr/ for the gate."
        )
    if not rows:
        return False, empty_rc, (
            f"Refusing to seed: row list is empty. Populate from "
            f"{source_path} first. Every row must cite a section of "
            f"the source file ({doc_label})."
        )
    return True, 0, None


def seed(session, rows, source_path):
    """Pure insertion logic. Returns (created, skipped) counts.

    Idempotence key: (tenant_id IS NULL, code, version). Existing rows
    are never mutated -- D4 is append-only; a shape change is a new
    (code, version+1) row.
    """
    if not Path(source_path).exists():
        raise FileNotFoundError(
            f"Source file required by ADR-0046 D5 missing: {source_path}"
        )
    created = 0
    skipped = 0
    for row in rows:
        existing = session.query(ReturnDefinition).filter_by(
            tenant_id=None,
            code=row["code"],
            version=row["version"],
        ).first()
        if existing is not None:
            skipped += 1
            continue
        session.add(ReturnDefinition(
            tenant_id=None,
            code=row["code"],
            name=row["name"],
            cadence=row["cadence"],
            applies_to=row.get("applies_to", "sacco"),
            active=row.get("active", True),
            version=row["version"],
            effective_from=row["effective_from"],
            filing_window_days=row.get("filing_window_days", 15),
        ))
        created += 1
    session.commit()
    return created, skipped


def main() -> int:
    # Gate 1: SACCO returns (ADR-0046 D5).
    ok, rc, msg = check_guards(SOURCE_PATH, SEED_ROWS)
    if not ok:
        print(msg, file=sys.stderr)
        return rc

    # Gate 2: moneylender returns (ADR-0053 D8). Distinct exit codes
    # (4/5) so main() distinguishes which source doc is missing.
    ok, rc, msg = check_guards(
        MONEYLENDER_SOURCE_PATH, MONEYLENDER_SEED_ROWS,
        missing_rc=4, empty_rc=5, doc_label="ADR-0053 D8",
    )
    if not ok:
        print(msg, file=sys.stderr)
        return rc

    # Both sources verified; seed both catalogues in one transaction
    # (seed() commits its own work).
    app = create_app()
    with app.app_context():
        c_sacco, s_sacco = seed(db.session, SEED_ROWS, SOURCE_PATH)
        print(
            f"SACCO returns: created {c_sacco}, skipped {s_sacco}."
        )
        c_ml, s_ml = seed(
            db.session, MONEYLENDER_SEED_ROWS, MONEYLENDER_SOURCE_PATH,
        )
        print(f"Moneylender returns: created {c_ml}, skipped {s_ml}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())