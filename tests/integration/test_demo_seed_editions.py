"""Tests for flask demo-seed-editions (Phase 10.9).

Verifies the CLI commands are registered and the moneylender seeder
guards against wrong-edition tenants.

Does NOT run the full 4-tenant seed in CI. That seed provisions
4 non-fixture tenants, which would persist through the test session
and could conflict with tests that assume fixture-only tenant state.
End-to-end verification of the full seed is by manual dev-DB run and
by the fact that a regression in any seeder surfaces immediately in
the manual run. Adding a fully-isolated end-to-end test requires
per-test tenant cleanup infrastructure (out of scope for this commit;
deferred to a follow-up).
"""

from __future__ import annotations

import pytest


def test_demo_seed_editions_command_registered(app):
    """Command is registered with the expected option set."""
    from click.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(app.cli, ["demo-seed-editions", "--help"])
    assert result.exit_code == 0, f"--help failed (exit {result.exit_code}):\n{result.output}"
    assert "--sacco-members" in result.output
    assert "--moneylender-members" in result.output
    assert "--hybrid-members" in result.output
    assert "--vsla-members" in result.output
    assert "--reset" in result.output


def test_seed_demo_moneylender_command_not_registered(app):
    """Command is internalized per [51] decision (s42/s43).

    Users invoke via demo-seed-editions. The direct command was removed
    to close the duplication surface. This test is a regression guard —
    if it starts passing (exit_code == 0), the command was accidentally
    re-introduced.
    """
    from click.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(
        app.cli,
        ["seed-demo-moneylender", "--help"],
    )
    assert result.exit_code != 0
    assert "No such command" in result.output


def test_seed_demo_moneylender_rejects_non_ml_tenant(app, tenant, capsys):
    """Direct call (post-[92b] refactor s44) rejects sacco tenants cleanly.

    Guard lives in fn body; survives internalize + module-level move.
    Direct call raises SystemExit(1) with "not moneylender" on stderr --
    same contract as the old Click-wrapped command.

    Was temporarily removed in s43 (fn was nested inside register_cli(),
    not importable). Restored in s44 after chunk 3 moved fn to module
    level. app_context() wrapper needed because @with_appcontext was
    removed in s43; direct call no longer auto-pushes context.
    """
    from app.cli import seed_demo_moneylender

    with app.app_context():
        with pytest.raises(SystemExit):
            seed_demo_moneylender(
                tenant=tenant["slug"],
                members=1,
                seed=42,
            )
    captured = capsys.readouterr()
    assert "not moneylender" in captured.err


def test_seed_demo_sacco_is_plain_function():
    """[seeder-api-consistency] s112: seed_demo_sacco internalized."""
    import click

    from app.seeds.sacco import seed_demo_sacco

    assert not isinstance(seed_demo_sacco, click.Command)


def test_seed_demo_vsla_is_plain_function():
    """[seeder-api-consistency] s112: seed_demo_vsla internalized."""
    import click

    from app.seeds.vsla import seed_demo_vsla

    assert not isinstance(seed_demo_vsla, click.Command)
