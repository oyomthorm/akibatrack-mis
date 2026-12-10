"""Tests for the global audit chain verifier (T13).

The verifier walks the full ``audit_log`` chain and detects tampered or
malformed rows. These tests plant known-broken rows and assert the
verifier reports them.

``audit_log`` is not RLS-protected (migration 0024), so plain session
queries see the full global chain -- no platform-admin flag needed.
"""

from sqlalchemy import text

from app.extensions import db


def _wipe_audit_log():
    """Delete every audit row. Only safe in tests (production is
    append-only)."""
    try:
        db.session.execute(text("DELETE FROM audit_log"))
        db.session.commit()
    except Exception:
        # Recover from an aborted transaction left by a prior failure.
        db.session.rollback()
        db.session.execute(text("DELETE FROM audit_log"))
        db.session.commit()


def _plant_row(prev_hash, row_hash, **extras):
    """Insert one audit row with the given hashes. Returns its id.

    ``**extras`` pass through to the AuditLog constructor; used by
    tests that need an explicit primary key (genesis row at id=1,
    id-gap probes at id=100/150).
    """
    from app.tenants.audit.models import AuditLog

    row = AuditLog(
        tenant_id=None,
        user_id=None,
        action="verify-test",
        entity="verify-test",
        prev_hash=prev_hash,
        row_hash=row_hash,
        **extras,
    )
    db.session.add(row)
    db.session.flush()
    return row.id


def test_verify_passes_on_empty_chain(app):
    """Baseline: empty audit_log reports OK."""
    from app.tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    with app.app_context():
        _wipe_audit_log()
        try:
            result = verify_global_chain()
            assert result["ok"] is True
            assert result["checked"] == 0
            assert result["break_at"] is None
            assert result["first_id"] is None
            assert result["last_id"] is None
        finally:
            _wipe_audit_log()


def test_verify_detects_link_break(app):
    """A row whose prev_hash disagrees with the prior row is reported."""
    from app.tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    with app.app_context():
        _wipe_audit_log()
        try:
            # Two clean rows then a broken third.
            _plant_row("0" * 64, "a" * 64)
            _plant_row("a" * 64, "b" * 64)
            broken_id = _plant_row("f" * 64, "c" * 64)
            db.session.commit()

            result = verify_global_chain()
            assert result["ok"] is False
            assert result["break_at"] == broken_id
            assert "Hash chain broken" in result["reason"]
        finally:
            _wipe_audit_log()


def test_verify_detects_malformed_row_hash(app):
    """A row with a non-hex row_hash is reported as broken."""
    from app.tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    with app.app_context():
        _wipe_audit_log()
        try:
            _plant_row("0" * 64, "a" * 64)
            broken_id = _plant_row("a" * 64, "X" * 64)  # not hex
            db.session.commit()

            result = verify_global_chain()
            assert result["ok"] is False
            assert result["break_at"] == broken_id
            assert "malformed row_hash" in result["reason"]
        finally:
            _wipe_audit_log()


def test_verify_detects_genesis_break(app):
    """A genesis row (id=1) with non-zero prev_hash is reported."""
    from app.tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    with app.app_context():
        _wipe_audit_log()
        try:
            broken_id = _plant_row("f" * 64, "a" * 64, id=1)
            db.session.commit()

            result = verify_global_chain()
            assert result["ok"] is False
            assert result["break_at"] == broken_id
            assert "Genesis" in result["reason"]
        finally:
            _wipe_audit_log()


def test_verify_ignores_id_gaps(app):
    """An id gap between two rows is noted in ``gaps`` but does not fail."""
    from app.tenants.audit.services.audit_verifier import (
        verify_global_chain,
    )

    with app.app_context():
        _wipe_audit_log()
        try:
            _plant_row("0" * 64, "a" * 64, id=100)
            _plant_row("b" * 64, "c" * 64, id=150)
            db.session.commit()

            result = verify_global_chain()
            assert result["ok"] is True
            assert result["break_at"] is None
            assert len(result["gaps"]) >= 1
        finally:
            _wipe_audit_log()
