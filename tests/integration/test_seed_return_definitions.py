"""Integration tests for seed() in ops/scripts/seed_return_definitions.py.

Writes real ReturnDefinition rows to the test DB and verifies idempotence
and field shapes. The autouse _wipe_tenant_tables fixture clears
return_definitions before and after each test, so each test starts from
zero rows.

Pure guard and D5-citation tests live in
tests/unit/test_seed_return_definitions.py.
"""

import importlib.util
import os
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SEED_SCRIPT = _REPO_ROOT / "ops" / "scripts" / "seed_return_definitions.py"


def _load_seed_module():
    spec = importlib.util.spec_from_file_location(
        "seed_return_definitions_integration_under_test",
        _SEED_SCRIPT,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def seed_mod():
    original_cwd = os.getcwd()
    try:
        module = _load_seed_module()
    finally:
        os.chdir(original_cwd)
    return module


# ---------------------------------------------------------------------------
# Idempotence
# ---------------------------------------------------------------------------


class TestSeedIdempotence:
    def test_creates_10_then_skips_all(self, seed_mod, db_session):
        created, skipped = seed_mod.seed(
            db_session,
            seed_mod.SEED_ROWS,
            seed_mod.SOURCE_PATH,
        )
        assert created == 10
        assert skipped == 0

        # Second call: idempotent on (tenant_id NULL, code, version)
        created, skipped = seed_mod.seed(
            db_session,
            seed_mod.SEED_ROWS,
            seed_mod.SOURCE_PATH,
        )
        assert created == 0
        assert skipped == 10


# ---------------------------------------------------------------------------
# Field shape on persisted rows
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# D4 append-only invariant (restored from pre-5a1c0d6 version)
# ---------------------------------------------------------------------------


class TestD4AppendOnly:
    def test_version_bump_is_new_row(self, seed_mod, db_session):
        """D4: v2 is a new row; v1 untouched."""
        # Use a temp source so this does not depend on the real gazette.
        import tempfile

        with tempfile.NamedTemporaryFile(
            "w",
            suffix=".md",
            delete=False,
            encoding="utf-8",
        ) as f:
            f.write("# stub source\n")
            source = Path(f.name)

        base = {
            "code": "TEST_APPENDONLY",
            "name": "Append-only probe",
            "cadence": "monthly",
            "applies_to": "sacco",
            "active": True,
            "effective_from": __import__("datetime").date(2026, 1, 1),
        }
        v1 = dict(base, version=1)
        v2 = dict(base, version=2)

        try:
            created, skipped = seed_mod.seed(db_session, [v1], source)
            assert (created, skipped) == (1, 0)

            # Second call: v2 must be a *new* row, not an update of v1.
            created, skipped = seed_mod.seed(db_session, [v2], source)
            assert (created, skipped) == (1, 0)

            rows = (
                db_session.query(
                    __import__(
                        "app.tenants.regulatory.models",
                        fromlist=["ReturnDefinition"],
                    ).ReturnDefinition,
                )
                .filter_by(tenant_id=None, code="TEST_APPENDONLY")
                .all()
            )
            versions = sorted(r.version for r in rows)
            assert versions == [1, 2], (
                "D4 append-only violated: expected versions [1, 2], " "got " + str(versions)
            )
        finally:
            import os

            os.unlink(source)


# ---------------------------------------------------------------------------
# FileNotFoundError does not insert (restored from pre-5a1c0d6 version)
# ---------------------------------------------------------------------------


class TestMissingSourceDoesNotInsert:
    def test_raises_and_no_rows_inserted(self, seed_mod, db_session, tmp_path):
        from app.tenants.regulatory.models import ReturnDefinition

        missing = tmp_path / "does-not-exist.md"
        dummy_row = {
            "code": "TEST_MISSING_SOURCE",
            "name": "Should never persist",
            "cadence": "monthly",
            "applies_to": "sacco",
            "active": True,
            "version": 1,
            "effective_from": __import__("datetime").date(2026, 1, 1),
        }

        with pytest.raises(FileNotFoundError):
            seed_mod.seed(db_session, [dummy_row], missing)

        # Safety property: the raise happened before any insert.
        count = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
                code="TEST_MISSING_SOURCE",
            )
            .count()
        )
        assert count == 0, (
            "seed() raised FileNotFoundError but inserted "
            + str(count)
            + " row(s). The existence check must precede any DB write."
        )


class TestSeedFieldShape:
    def test_rows_have_expected_values(self, seed_mod, db_session):
        from app.tenants.regulatory.models import ReturnDefinition

        seed_mod.seed(db_session, seed_mod.SEED_ROWS, seed_mod.SOURCE_PATH)

        definitions = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
            )
            .all()
        )
        assert len(definitions) == 10

        by_code = {d.code: d for d in definitions}
        assert by_code["sacco.risk_classification"].cadence == "quarterly"
        assert by_code["sacco.liquidity"].cadence == "monthly"
        assert by_code["sacco.annual_financials"].cadence == "annual"

        for d in definitions:
            assert d.version == 1
            assert d.active is True
            assert d.applies_to == "sacco"
            assert d.effective_from.isoformat() == "2020-03-20"


class TestMoneylenderSeedIdempotence:
    def test_creates_4_then_skips_all(self, seed_mod, db_session):
        created, skipped = seed_mod.seed(
            db_session,
            seed_mod.MONEYLENDER_SEED_ROWS,
            seed_mod.MONEYLENDER_SOURCE_PATH,
        )
        assert created == 4
        assert skipped == 0
        created, skipped = seed_mod.seed(
            db_session,
            seed_mod.MONEYLENDER_SEED_ROWS,
            seed_mod.MONEYLENDER_SOURCE_PATH,
        )
        assert created == 0
        assert skipped == 4


class TestMoneylenderFieldShape:
    def test_rows_have_expected_values(self, seed_mod, db_session):
        from app.tenants.regulatory.models import ReturnDefinition

        seed_mod.seed(
            db_session,
            seed_mod.MONEYLENDER_SEED_ROWS,
            seed_mod.MONEYLENDER_SOURCE_PATH,
        )
        defs = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
                applies_to="moneylender",
            )
            .all()
        )
        assert len(defs) == 4
        by_code = {d.code: d for d in defs}
        assert by_code["ml.loan_products_rates"].cadence == "annual"
        assert by_code["ml.portfolio_summary"].cadence == "monthly"
        assert by_code["ml.interest_income"].cadence == "monthly"
        assert by_code["ml.write_offs"].cadence == "quarterly"
        for d in defs:
            assert d.version == 1
            assert d.active is True
            assert d.applies_to == "moneylender"
            assert d.effective_from.isoformat() == "2020-03-20"


class TestCombinedSeed:
    def test_both_catalogues_seed_14_rows(self, seed_mod, db_session):
        from app.tenants.regulatory.models import ReturnDefinition

        seed_mod.seed(db_session, seed_mod.SEED_ROWS, seed_mod.SOURCE_PATH)
        seed_mod.seed(
            db_session,
            seed_mod.MONEYLENDER_SEED_ROWS,
            seed_mod.MONEYLENDER_SOURCE_PATH,
        )
        total = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
            )
            .count()
        )
        assert total == 14
        sacco = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
                applies_to="sacco",
            )
            .count()
        )
        ml = (
            db_session.query(ReturnDefinition)
            .filter_by(
                tenant_id=None,
                applies_to="moneylender",
            )
            .count()
        )
        assert sacco == 10
        assert ml == 4
