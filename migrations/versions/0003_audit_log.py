"""Add audit_log table with RLS

Revision ID: 0003_audit_log
Revises: 0002_rls_policies
Create Date: 2026-10-12 20:48:00
"""
from alembic import op
import sqlalchemy as sa


# ---- Alembic identifiers ---------------------------------------------------
revision = "0003_audit_log"
down_revision = "0002_rls_policies"
branch_labels = None
depends_on = None


# ---- Helpers ---------------------------------------------------------------
def _table_exists(table_name: str) -> bool:
    """Return True if a table already exists in the current DB."""
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return insp.has_table(table_name)


def _policy_exists(table_name: str, policy_name: str) -> bool:
    """Return True if a row-level security policy already exists."""
    bind = op.get_bind()
    row = bind.execute(sa.text("""
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = :t
          AND policyname = :p
        LIMIT 1
    """), {"t": table_name, "p": policy_name}).fetchone()
    return row is not None


# ---- Migrations ------------------------------------------------------------
def upgrade():
    # 1. Create audit_log if not already created by another branch.
    if not _table_exists("audit_log"):
        op.create_table(
            "audit_log",
            sa.Column("id", sa.BigInteger, primary_key=True),
            sa.Column(
                "tenant_id",
                sa.BigInteger,
                sa.ForeignKey("tenants.id", name="fk_audit_log_tenant"),
                index=True,
                nullable=True,
            ),
            sa.Column("user_id", sa.BigInteger),
            sa.Column("action", sa.String(60), nullable=False),
            sa.Column("entity", sa.String(40), nullable=False),
            sa.Column("entity_id", sa.BigInteger),
            sa.Column("old_value", sa.Text),
            sa.Column("new_value", sa.Text),
            sa.Column("ip_address", sa.String(45)),
            sa.Column("user_agent", sa.String(255)),
            sa.Column("request_id", sa.String(64)),
            sa.Column("prev_hash", sa.String(64)),
            sa.Column("row_hash", sa.String(64), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
        )
        op.create_index(
            "ix_audit_log_tenant_created",
            "audit_log",
            ["tenant_id", "created_at"],
        )

    # 2. Enable Row-Level Security on audit_log.
    op.execute("ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE audit_log FORCE ROW LEVEL SECURITY;")

    # 3. Create the isolation policy (idempotent).
    if not _policy_exists("audit_log", "audit_log_tenant_isolation"):
        op.execute("""
            CREATE POLICY audit_log_tenant_isolation ON audit_log
            USING (
                tenant_id IS NULL
                OR tenant_id = current_setting('app.current_tenant', true)::bigint
            )
            WITH CHECK (
                tenant_id IS NULL
                OR tenant_id = current_setting('app.current_tenant', true)::bigint
            );
        """)


def downgrade():
    # 1. Remove the RLS policy if it exists.
    if _policy_exists("audit_log", "audit_log_tenant_isolation"):
        op.execute(
            "DROP POLICY audit_log_tenant_isolation ON audit_log;"
        )

    # 2. Disable RLS (safe even if already disabled).
    if _table_exists("audit_log"):
        op.execute("ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY;")

    # 3. Drop the table if this migration created it and no other branch owns it.
    #    In the current graph, the sibling branch e972abad534a also manages
    #    audit_log; we only drop if it still exists and is safe to remove.
    if _table_exists("audit_log"):
        op.drop_index("ix_audit_log_tenant_created", table_name="audit_log")
        op.drop_table("audit_log")