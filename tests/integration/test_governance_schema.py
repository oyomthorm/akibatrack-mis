"""Schema-level tests for Phase 10.3a governance tables (ADR-0057 D12 + D2)."""

from sqlalchemy import text

from app.extensions import db


def _table_exists(name):
    return (
        db.session.execute(
            text("SELECT 1 FROM pg_tables WHERE tablename = :t"), {"t": name}
        ).scalar()
        is not None
    )


def _index_exists(name):
    return (
        db.session.execute(
            text("SELECT 1 FROM pg_indexes WHERE indexname = :i"), {"i": name}
        ).scalar()
        is not None
    )


def _constraint_exists(name, table):
    return (
        db.session.execute(
            text(
                "SELECT 1 FROM pg_constraint "
                "WHERE conname = :n AND conrelid = CAST(:t AS regclass)"
            ),
            {"n": name, "t": table},
        ).scalar()
        is not None
    )


def _policy_exists(table, name):
    return (
        db.session.execute(
            text("SELECT 1 FROM pg_policies " "WHERE tablename = :t AND policyname = :n"),
            {"t": table, "n": name},
        ).scalar()
        is not None
    )


def test_three_governance_tables_exist(app):
    with app.app_context():
        for t in ("position_catalogue", "body_catalogue", "governance_members"):
            assert _table_exists(t), f"missing table: {t}"


def test_rls_enabled_and_forced_on_all_three(app):
    with app.app_context():
        for t in ("position_catalogue", "body_catalogue", "governance_members"):
            row = db.session.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity " "FROM pg_class WHERE relname = :t"
                ),
                {"t": t},
            ).first()
            assert row is not None, f"{t} not in pg_class"
            assert row[0] is True, f"{t} relrowsecurity=false"
            assert row[1] is True, f"{t} relforcerowsecurity=false"


def test_tenant_isolation_policies_present(app):
    with app.app_context():
        for t in ("position_catalogue", "body_catalogue", "governance_members"):
            assert _policy_exists(
                t, f"{t}_tenant_isolation"
            ), f"missing policy: {t}_tenant_isolation"


def test_governance_members_has_four_indexes(app):
    with app.app_context():
        for idx in (
            "ix_governance_members_tenant_body_status",
            "ix_governance_members_tenant_person_status",
            "ix_governance_members_tenant_term_end",
            "ix_governance_members_active_unique",
        ):
            assert _index_exists(idx), f"missing index: {idx}"


def test_active_unique_index_has_active_predicate(app):
    with app.app_context():
        defn = db.session.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE indexname = 'ix_governance_members_active_unique'"
            )
        ).scalar()
        assert defn is not None
        assert "UNIQUE" in defn
        assert "ACTIVE" in defn


def test_status_check_constraint_present(app):
    with app.app_context():
        assert _constraint_exists("ck_governance_members_status", "governance_members")


def test_appointment_source_check_constraint_present(app):
    with app.app_context():
        assert _constraint_exists("ck_governance_members_appointment_source", "governance_members")


def test_entity_type_check_constraint_present(app):
    with app.app_context():
        assert _constraint_exists("ck_governance_members_entity_type", "governance_members")


def test_governance_members_has_expected_columns(app):
    with app.app_context():
        cols = {
            r[0]
            for r in db.session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'governance_members'"
                )
            ).all()
        }
        expected = {
            "id",
            "tenant_id",
            "entity_type",
            "entity_id",
            "body_code",
            "position_code",
            "person_user_id",
            "term_start",
            "term_end",
            "status",
            "appointment_source",
            "removed_reason",
            "removed_at",
            "created_at",
            "updated_at",
        }
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"


def test_person_user_id_fk_is_restrict(app):
    with app.app_context():
        actions = {
            r[0]
            for r in db.session.execute(
                text(
                    "SELECT confdeltype FROM pg_constraint "
                    "WHERE conrelid = 'governance_members'::regclass "
                    "AND contype = 'f'"
                )
            ).all()
        }
        # confdeltype: r=RESTRICT, a=NO ACTION, c=CASCADE, n=SET NULL, d=SET DEFAULT
        assert "r" in actions, f"no RESTRICT FK found; actions={actions}"
