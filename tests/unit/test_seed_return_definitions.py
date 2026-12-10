"""Unit tests for ops/scripts/seed_return_definitions.py (ADR-0046 D5).

Pure tests -- no DB, no app context. Covers:

  - check_guards() all three branches (missing source rc=2, empty rows
    rc=3, both present rc=0)
  - seed() raises FileNotFoundError on missing source before touching
    the session (verified by passing session=None)
  - D5 citation: every SEED_ROWS code appears in
    docs/regulatory/umra-returns-source.md
  - Enum validation: cadence and applies_to are model-enum members, so
    the model CHECK constraints will accept them

The DB-touching tests (insertion + idempotence) live in
tests/integration/test_seed_return_definitions.py.

Loaded via importlib because ops/scripts/ is a scripts folder, not a
package -- `from ops.scripts.seed_return_definitions import ...` fails
at pytest collection time.
"""

import importlib.util
import os
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SEED_SCRIPT = _REPO_ROOT / "ops" / "scripts" / "seed_return_definitions.py"
_SOURCE_DOC = _REPO_ROOT / "docs" / "regulatory" / "umra-returns-source.md"
_ML_SOURCE_DOC = _REPO_ROOT / "docs" / "regulatory" / "moneylender-returns-source.md"


def _load_seed_module():
    spec = importlib.util.spec_from_file_location(
        "seed_return_definitions_unit_under_test",
        _SEED_SCRIPT,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def seed_mod():
    # The seed script does os.chdir(_REPO_ROOT) and sys.path.insert at
    # module scope. Run it, capture the module, then restore cwd so
    # subsequent tests that use relative paths are unaffected.
    original_cwd = os.getcwd()
    try:
        module = _load_seed_module()
    finally:
        os.chdir(original_cwd)
    return module


# ---------------------------------------------------------------------------
# check_guards -- pure
# ---------------------------------------------------------------------------


class TestCheckGuards:
    def test_missing_source_returns_rc_2(self, seed_mod, tmp_path):
        missing = tmp_path / "does-not-exist.md"
        ok, rc, msg = seed_mod.check_guards(missing, [{"code": "x"}])
        assert ok is False
        assert rc == 2
        assert "D5" in msg
        assert str(missing) in msg

    def test_empty_rows_returns_rc_3(self, seed_mod, tmp_path):
        source = tmp_path / "source.md"
        source.write_text("# placeholder", encoding="utf-8")
        ok, rc, msg = seed_mod.check_guards(source, [])
        assert ok is False
        assert rc == 3
        assert "empty" in msg.lower()

    def test_both_present_returns_rc_0(self, seed_mod, tmp_path):
        source = tmp_path / "source.md"
        source.write_text("# placeholder", encoding="utf-8")
        ok, rc, msg = seed_mod.check_guards(source, [{"code": "x"}])
        assert ok is True
        assert rc == 0
        assert msg is None

    def test_real_source_and_seed_rows_pass(self, seed_mod):
        ok, rc, msg = seed_mod.check_guards(
            seed_mod.SOURCE_PATH,
            seed_mod.SEED_ROWS,
        )
        assert ok is True, msg
        assert rc == 0


# ---------------------------------------------------------------------------
# seed() raises on missing source before touching session
# ---------------------------------------------------------------------------


class TestSeedRaisesOnMissingSource:
    def test_raises_file_not_found(self, seed_mod, tmp_path):
        missing = tmp_path / "missing.md"
        # Pass None as session: proves the raise happens before any
        # session access.
        with pytest.raises(FileNotFoundError):
            seed_mod.seed(None, [{"code": "x"}], missing)


# ---------------------------------------------------------------------------
# D5 citation -- every SEED_ROWS code must appear in the source doc
# ---------------------------------------------------------------------------


class TestD5Citation:
    def test_every_seed_code_cited_in_source(self, seed_mod):
        source_text = _SOURCE_DOC.read_text(encoding="utf-8")
        missing = [row["code"] for row in seed_mod.SEED_ROWS if row["code"] not in source_text]
        assert not missing, (
            "SEED_ROWS entries not cited in "
            + _SOURCE_DOC.name
            + ": "
            + str(missing)
            + ". Every return definition must be "
            "transcribed from the gazette before seeding (ADR-0046 D5). "
            "Add the code to the source doc first, or remove it from "
            "SEED_ROWS."
        )

    def test_ten_seed_rows_expected(self, seed_mod):
        # Canary. If SEED_ROWS grows or shrinks, the source doc and
        # this assertion must both be updated in the same commit.
        assert len(seed_mod.SEED_ROWS) == 10

    def test_cadence_values_are_enum_members(self, seed_mod):
        from app.tenants.regulatory.models import RETURN_CADENCES

        valid = set(RETURN_CADENCES)
        for row in seed_mod.SEED_ROWS:
            assert row["cadence"] in valid, (
                row["code"]
                + " cadence "
                + row["cadence"]
                + " not in "
                + str(valid)
                + ". Model CHECK would reject."
            )

    def test_applies_to_values_are_enum_members(self, seed_mod):
        from app.tenants.regulatory.models import RETURN_APPLIES_TO

        valid = set(RETURN_APPLIES_TO)
        for row in seed_mod.SEED_ROWS:
            assert row["applies_to"] in valid, (
                row["code"]
                + " applies_to "
                + row["applies_to"]
                + " not in "
                + str(valid)
                + ". Model CHECK would reject."
            )

    def test_four_moneylender_rows_expected(self, seed_mod):
        # Canary for MONEYLENDER_SEED_ROWS.
        assert len(seed_mod.MONEYLENDER_SEED_ROWS) == 4

    def test_every_moneylender_code_cited_in_source(self, seed_mod):
        source_text = _ML_SOURCE_DOC.read_text(encoding="utf-8")
        missing = [
            row["code"] for row in seed_mod.MONEYLENDER_SEED_ROWS if row["code"] not in source_text
        ]
        assert not missing, (
            "MONEYLENDER_SEED_ROWS entries not cited in "
            + _ML_SOURCE_DOC.name
            + ": "
            + str(missing)
        )


class TestMoneylenderGuards:
    def test_missing_source_returns_rc_4(self, seed_mod, tmp_path):
        missing = tmp_path / "does-not-exist.md"
        ok, rc, msg = seed_mod.check_guards(
            missing,
            [{"code": "x"}],
            missing_rc=4,
            empty_rc=5,
        )
        assert ok is False
        assert rc == 4
        assert str(missing) in msg

    def test_empty_rows_returns_rc_5(self, seed_mod, tmp_path):
        source = tmp_path / "source.md"
        source.write_text("# placeholder", encoding="utf-8")
        ok, rc, msg = seed_mod.check_guards(
            source,
            [],
            missing_rc=4,
            empty_rc=5,
        )
        assert ok is False
        assert rc == 5

    def test_both_present_returns_rc_0(self, seed_mod, tmp_path):
        source = tmp_path / "source.md"
        source.write_text("# placeholder", encoding="utf-8")
        ok, rc, msg = seed_mod.check_guards(
            source,
            [{"code": "x"}],
            missing_rc=4,
            empty_rc=5,
        )
        assert ok is True
        assert rc == 0
        assert msg is None

    def test_real_moneylender_source_and_seed_rows_pass(self, seed_mod):
        ok, rc, msg = seed_mod.check_guards(
            seed_mod.MONEYLENDER_SOURCE_PATH,
            seed_mod.MONEYLENDER_SEED_ROWS,
            missing_rc=4,
            empty_rc=5,
            doc_label="ADR-0053 D8",
        )
        assert ok is True, msg
        assert rc == 0
