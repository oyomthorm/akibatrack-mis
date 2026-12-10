"""Add plans, plan_features, and subscriptions.

Revision ID: 0006_plans
Revises: 0005_roles_no_rls
Create Date: 2026-10-13
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_plans"
down_revision = "0005_roles_no_rls"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "plans",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("monthly_price", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="UGX"),
        sa.Column("max_members", sa.Integer, nullable=False, server_default="50"),
        sa.Column("max_branches", sa.Integer, nullable=False, server_default="1"),
        sa.Column("max_users", sa.Integer, nullable=False, server_default="3"),
        sa.Column("is_public", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="100"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_plans_code", "plans", ["code"])

    op.create_table(
        "plan_features",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("plan_id", sa.BigInteger,
                  sa.ForeignKey("plans.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("limit_value", sa.Integer),
        sa.Column("description", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("plan_id", "code", name="ux_plan_feature_code"),
    )
    op.create_index("ix_plan_features_plan", "plan_features", ["plan_id"])

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger,
                  sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("plan_id", sa.BigInteger,
                  sa.ForeignKey("plans.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("started_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True)),
        sa.Column("current_period_end", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('active','past_due','cancelled','trial','suspended')",
            name="ck_subscriptions_status",
        ),
    )
    op.create_index("ix_subscriptions_tenant", "subscriptions", ["tenant_id"])
    op.create_index("ix_subscriptions_plan", "subscriptions", ["plan_id"])
    op.create_index("ix_subscriptions_tenant_status", "subscriptions",
                    ["tenant_id", "status"])

    op.execute("ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE subscriptions FORCE ROW LEVEL SECURITY;")
    op.execute("""
        CREATE POLICY subscriptions_tenant_isolation ON subscriptions
        USING (tenant_id = current_setting('app.current_tenant', true)::bigint)
        WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint);
    """)

    op.execute("""
        INSERT INTO plans (code, name, description, monthly_price, currency,
                           max_members, max_branches, max_users, is_public,
                           sort_order, active)
        VALUES
          ('free',       'Free',       'For small savings groups (<= 50 members)',
           0,     'UGX', 50,    1,  3,   true,  10, true),
          ('standard',   'Standard',   'For growing SACCOs (<= 500 members)',
           150000,'UGX', 500,   3,  20,  true,  20, true),
          ('premium',    'Premium',    'For established SACCOs (<= 2,000 members)',
           400000,'UGX', 2000,  10, 100, true,  30, true),
          ('enterprise', 'Enterprise', 'For large SACCOs, unions, on-prem',
           0,     'UGX', 100000,100,1000,false, 40, true);
    """)

    op.execute("""
        INSERT INTO plan_features (plan_id, code, enabled, description)
        SELECT id, 'core',       true,  'Core member and savings management' FROM plans
        UNION ALL
        SELECT id, 'sms',        code IN ('standard','premium','enterprise'),
                                    'Outbound SMS notifications' FROM plans
        UNION ALL
        SELECT id, 'api_access', code IN ('premium','enterprise'),
                                    'REST API access' FROM plans
        UNION ALL
        SELECT id, 'custom_domain', code IN ('premium','enterprise'),
                                    'Custom domain' FROM plans
        UNION ALL
        SELECT id, 'on_prem',    code = 'enterprise',
                                    'On-premise deployment option' FROM plans;
    """)


def downgrade():
    op.execute("DROP POLICY IF EXISTS subscriptions_tenant_isolation ON subscriptions;")
    op.execute("ALTER TABLE subscriptions DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_subscriptions_tenant_status", table_name="subscriptions")
    op.drop_index("ix_subscriptions_plan", table_name="subscriptions")
    op.drop_index("ix_subscriptions_tenant", table_name="subscriptions")
    op.drop_table("subscriptions")
    op.drop_index("ix_plan_features_plan", table_name="plan_features")
    op.drop_table("plan_features")
    op.drop_index("ix_plans_code", table_name="plans")
    op.drop_table("plans")