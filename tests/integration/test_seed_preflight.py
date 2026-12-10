"""Tests for app/seeds/preflight.py ([90] guard).

Five tests:
  - 4 exercise the strict path (explicitly force _is_testing=False; the
    check runs, raises SystemExit on drift, no-ops when at head)
  - 1 exercises the TESTING skip (force _is_testing=True; check is a
    no-op even with stale rev)

Each test isolates via monkeypatch on the three internals. No DB state
is touched, no schema is mutated, no seed runs.
"""

from __future__ import annotations

import pytest

from app.seeds import preflight as pf


def test_passes_when_current_equals_head(monkeypatch):
    monkeypatch.setattr(pf, "_is_testing", lambda: False)
    monkeypatch.setattr(pf, "_get_head_revs", lambda: ["0068_escrow_retention_utc"])
    monkeypatch.setattr(pf, "_get_current_rev", lambda: "0068_escrow_retention_utc")
    pf.ensure_db_at_head()  # must not raise


def test_raises_when_current_behind_head(monkeypatch):
    monkeypatch.setattr(pf, "_is_testing", lambda: False)
    monkeypatch.setattr(pf, "_get_head_revs", lambda: ["0068_escrow_retention_utc"])
    monkeypatch.setattr(pf, "_get_current_rev", lambda: "0064_governance_term_signal")
    with pytest.raises(SystemExit) as exc:
        pf.ensure_db_at_head()
    msg = str(exc.value)
    assert "DB schema is not at head" in msg
    assert "0064_governance_term_signal" in msg
    assert "0068_escrow_retention_utc" in msg
    assert "flask --app app db upgrade" in msg


def test_raises_when_version_table_missing(monkeypatch):
    monkeypatch.setattr(pf, "_is_testing", lambda: False)
    monkeypatch.setattr(pf, "_get_head_revs", lambda: ["0068_escrow_retention_utc"])
    monkeypatch.setattr(pf, "_get_current_rev", lambda: None)
    with pytest.raises(SystemExit) as exc:
        pf.ensure_db_at_head()
    msg = str(exc.value)
    assert "(none)" in msg
    assert "flask --app app db upgrade" in msg


def test_raises_when_multiple_heads(monkeypatch):
    monkeypatch.setattr(pf, "_is_testing", lambda: False)
    monkeypatch.setattr(pf, "_get_head_revs", lambda: ["abc123", "def456"])
    monkeypatch.setattr(pf, "_get_current_rev", lambda: "abc123")
    with pytest.raises(SystemExit) as exc:
        pf.ensure_db_at_head()
    msg = str(exc.value)
    assert "2 migration heads found" in msg
    assert "db merge" in msg


def test_skips_when_testing_mode(monkeypatch):
    """Preflight is a no-op under pytest: test DBs use create_all(), not alembic."""
    monkeypatch.setattr(pf, "_is_testing", lambda: True)
    monkeypatch.setattr(pf, "_get_head_revs", lambda: ["0068_escrow_retention_utc"])
    monkeypatch.setattr(pf, "_get_current_rev", lambda: "0064_governance_term_signal")
    pf.ensure_db_at_head()  # must NOT raise despite stale rev
