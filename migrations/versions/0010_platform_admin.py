"""Platform admin: nullable tenant_id on users/user_sessions, RLS relaxation,
impersonation_sessions table, platform_admin role seed.

Phase 1 Part 4 (ADR-0017, ADR-0018).

Six discrete changes:

  1. users.tenant_id           → nullable (platform staff have no tenant)
  2. user_sessions.tenant_id   → nullable (platform admin sessions)
  3. users RLS policy          → allow tenant_id IS NULL
  4. user_sessions RLS policy  → allow tenant_id IS NULL
  5. impersonation_sessions    → new table (platform-scoped, no RLS)
  6. platform_admin role       → seed if missing

Not changed: audit_log. The impersonation context is stored inside
new_value JSON as a reserved `_impersonation` key, so no schema change
is needed for that.

Idempotent: safe to re-run.

Revision ID: 0010_platform_admin
Revises: 0009_billing_hardening
Create Date: 2026-10-13
"""

from alembic import op
import sqlalchemy as sa


revision = "0010_platform_admin"
down_revision = "0009_billing_hardening"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _policy_exists(bind, table_name: str, policy_name: str) -> bool:
    row = bind.execute(sa.text("""
        SELECT 1 FROM pg_policies
        WHERE schemaname = current_schema()
          AND tablename = :t
          AND policyname = :p
        LIMIT 1
    """), {"t": table_name, "p": policy_name}).fetchone()
    return row is not None


def _table_exists(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _column_is_nullable(bind, table_name: str, column_name: str) -> bool:
    row = bind.execute(sa.text("""
        SELECT is_nullable FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = :t
          AND column_name = :c
    """), {"t": table_name, "c": column_name}).fetchone()
    return row is not None and row[0] == "YES"


# ---------------------------------------------------------------------------
# Upgrade
# ---------------------------------------------------------------------------


def upgrade():
    bind = op.get_bind()

    # ------------------------------------------------------------------
    # 1. users.tenant_id → nullable
    # ------------------------------------------------------------------
    if not _column_is_nullable(bind, "users", "tenant_id"):
        op.alter_column(
            "users",
            "tenant_id",
            existing_type=sa.BigInteger,
            nullable=True,
        )

    # ------------------------------------------------------------------
    # 2. user_sessions.tenant_id → nullable
    # ------------------------------------------------------------------
    if not _column_is_nullable(bind, "user_sessions", "tenant_id"):
        op.alter_column(
            "user_sessions",
            "tenant_id",
            existing_type=sa.BigInteger,
            nullable=True,
        )

    # ------------------------------------------------------------------
    # 3. users RLS policy → permissive
    #
    # Matches the shape used by audit_log (ADR-0002 §4, ADR-0018):
    #
    #   - platform-admin context: all rows visible
    #   - tenant context:         rows with tenant_id = current
    #   - NULL tenant rows:       always visible (platform staff)
    #
    # The `tenant_id IS NULL` branch is what lets a platform admin
    # list other platform admins.
    # ------------------------------------------------------------------
    op.execute("DROP POLICY IF EXISTS users_tenant_isolation ON users;")
    op.execute("""
        CREATE POLICY users_tenant_isolation ON users
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)

    # ------------------------------------------------------------------
    # 4. user_sessions RLS policy → permissive
    # ------------------------------------------------------------------
    op.execute(
        "DROP POLICY IF EXISTS user_sessions_tenant_isolation ON user_sessions;"
    )
    op.execute("""
        CREATE POLICY user_sessions_tenant_isolation ON user_sessions
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)

    # ------------------------------------------------------------------
    # 5. impersonation_sessions table
    #
    # Platform-scoped: no RLS. Only platform admins read these rows.
    # ------------------------------------------------------------------
    if not _table_exists(bind, "impersonation_sessions"):
        op.create_table(
            "impersonation_sessions",
            sa.Column("id", sa.BigInteger, primary_key=True),
            sa.Column(
                "platform_admin_id",
                sa.BigInteger,
                sa.ForeignKey("users.id"),
                nullable=False,
                index=True,
            ),
            sa.Column(
                "tenant_id",
                sa.BigInteger,
                sa.ForeignKey("tenants.id"),
                nullable=False,
                index=True,
            ),
            sa.Column("reason", sa.Text, nullable=False),
            sa.Column("ip", sa.String(45)),
            sa.Column("user_agent", sa.String(255)),
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "last_seen_at",
                sa.DateTime(timezone=True),
                nullable=False,
            ),
            sa.Column("ended_at", sa.DateTime(timezone=True)),
            sa.Column("ended_reason", sa.String(40)),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Index(
                "ix_impersonation_sessions_admin_active",
                "platform_admin_id",
                "ended_at",
            ),
            sa.Index(
                "ix_impersonation_sessions_tenant",
                "tenant_id",
                "started_at",
            ),
            sa.CheckConstraint(
                "ended_at IS NULL OR ended_reason IS NOT NULL",
                name="ck_impersonation_session_end_consistency",
            ),
            sa.CheckConstraint(
                "ended_reason IS NULL OR ended_reason IN "
                "('manual','idle_timeout','logout','admin_disabled',"
                "'tenant_inactive')",
                name="ck_impersonation_session_end_reason",
            ),
        )

    # ------------------------------------------------------------------
    # 6. Seed the platform_admin role
    #
    # Idempotent: only inserts if missing. Matches the pattern used by
    # `flask seed-platform`.
    # ------------------------------------------------------------------
    bind.execute(sa.text("""
        INSERT INTO roles (name, description, created_at, updated_at)
        SELECT 'platform_admin',
               'SaaS operator. Manages tenants, plans, billing, and platform staff.',
               now(), now()
        WHERE NOT EXISTS (
            SELECT 1 FROM roles
            WHERE name = 'platform_admin' AND tenant_id IS NULL
        );
    """))


# ---------------------------------------------------------------------------
# Downgrade
# ---------------------------------------------------------------------------


def downgrade():
    bind = op.get_bind()

    # 6. Remove the platform_admin role — but only if it exists.
    #    We do NOT delete any users that hold the role; the caller
    #    must have removed those first. If they exist, the FK from
    #    users.role_id will prevent the delete (no ON DELETE CASCADE).
    bind.execute(sa.text("""
        DELETE FROM roles
        WHERE name = 'platform_admin' AND tenant_id IS NULL;
    """))

    # 5. Drop impersonation_sessions.
    if _table_exists(bind, "impersonation_sessions"):
        op.drop_table("impersonation_sessions")

    # 4. Restore user_sessions RLS policy to strict.
    op.execute(
        "DROP POLICY IF EXISTS user_sessions_tenant_isolation ON user_sessions;"
    )
    op.execute("""
        CREATE POLICY user_sessions_tenant_isolation ON user_sessions
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)

    # 3. Restore users RLS policy to strict.
    op.execute("DROP POLICY IF EXISTS users_tenant_isolation ON users;")
    op.execute("""
        CREATE POLICY users_tenant_isolation ON users
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)

    # 2. user_sessions.tenant_id → NOT NULL.
    #    Guard: refuse if any row has NULL tenant_id (would break the
    #    migration). The user is expected to remove platform staff
    #    accounts before downgrading.
    null_count = bind.execute(sa.text(
        "SELECT COUNT(*) FROM user_sessions WHERE tenant_id IS NULL"
    )).scalar()
    if null_count:
        raise RuntimeError(
            f"Cannot downgrade: {null_count} user_sessions rows have "
            f"tenant_id = NULL. Delete or reassign them first."
        )
    op.alter_column(
        "user_sessions",
        "tenant_id",
        existing_type=sa.BigInteger,
        nullable=False,
    )

    # 1. users.tenant_id → NOT NULL.
    null_count = bind.execute(sa.text(
        "SELECT COUNT(*) FROM users WHERE tenant_id IS NULL"
    )).scalar()
    if null_count:
        raise RuntimeError(
            f"Cannot downgrade: {null_count} users rows have tenant_id = NULL. "
            f"Delete or reassign platform staff accounts first."
        )
    op.alter_column(
        "users",
        "tenant_id",
        existing_type=sa.BigInteger,
        nullable=False,
    )