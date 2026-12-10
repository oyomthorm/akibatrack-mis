"""Regression guard for [100]: RLS on savings_requests / loan_repayment_requests.

Migrations 0073/0074 created tenant-scoped tables with no row-level
security. Migration 0075 (this closes [100]) adds strict policies for
both. This test asserts the migration is present and declares the
concrete policy intent -- the tuple, the ENABLE/FORCE calls, and the
CREATE POLICY template.

Static-analysis test; no DB required. Guards against accidental
removal of 0075 (which would silently re-open the gap) and against
a refactor that drops any of the RLS declarations from it.

Not a general TENANT_TABLES-vs-migrations inventory. See the
deferred [100-b] full-audit scope.
"""

from pathlib import Path

_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "migrations" / "versions"
_MIGRATION_0075 = _MIGRATIONS_DIR / "0075_savings_loan_requests_rls.py"


def test_migration_0075_declares_rls_for_savings_and_loan_requests():
    """Both tables must be present in the 0075 RLS tuple and loop."""
    assert _MIGRATION_0075.is_file(), (
        f"migration 0075 not found at {_MIGRATION_0075}; "
        "[100] regression: RLS policies for savings_requests and "
        "loan_repayment_requests are missing"
    )
    src = _MIGRATION_0075.read_text(encoding="utf-8")

    assert '"savings_requests"' in src, "savings_requests not declared in 0075"
    assert '"loan_repayment_requests"' in src, "loan_repayment_requests not declared in 0075"
    assert "ENABLE ROW LEVEL SECURITY" in src, "ENABLE RLS not in 0075 upgrade()"
    assert "FORCE ROW LEVEL SECURITY" in src, "FORCE RLS not in 0075 upgrade()"
    assert (
        "CREATE POLICY {table}_tenant_isolation" in src
    ), "CREATE POLICY template not in 0075 helper"
