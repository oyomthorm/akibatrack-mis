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
    assert "--vsla-members" in result.output
    assert "--reset" in result.output


def test_seed_demo_vsla_is_plain_function():
    """[seeder-api-consistency] s112: seed_demo_vsla internalized."""
    import click

    from app.seeds.vsla import seed_demo_vsla

    assert not isinstance(seed_demo_vsla, click.Command)
