"""governance_structure - Phase 10.3a (ADR-0057).

Revision ID: 0062_governance_structure
Revises: 0061_loan_collaterals
Create Date: 2026-11-05

Three new tenant-scoped tables per ADR-0057 D12:

- position_catalogue   -- position codes + metadata (D3)
- body_catalogue       -- body codes + jurisdiction tags + metadata (D4)
- governance_members   -- the term primitive (D2)

All three: strict TENANT_TABLES with {table}_tenant_isolation policy,
FORCE ROW LEVEL SECURITY, matching migrations 0060 (egress) and
0061 (loan_collaterals). This is the 4th occurrence of the
TENANT_TABLES / _WIPE_ORDER pattern (Phase 8 group = 1st, DSR/anomaly
= 2nd, egress = 3rd), documented in ADR-0057 Consequences and
handoff section 8 trap log.

Migration number correction: ADR-0057 D12's inline SQL still names
0061_governance_structure.py (R1's original allocation). ADR-0057 R2
re-allocated to 0062 because Phase 10.1 (collateral register) shipped
first as 0061_loan_collaterals. This migration is 0062 per R2.

D2 vs D12 divergence: D2 describes a generalized tuple
(entity_type, entity_id, body_code, ...) intended for SACCO, Group,
and (deferred) Moneylender entities. D12's authoritative SQL has
only tenant_id. Decision at 10.3a open: D12 wins; groups continue
on group_positions per D10/D13; moneylender deferred per ADR-0053
D16. R3 records this. Only SACCO uses the primitive in v1; if a
future edition needs a second entity shape, add the columns then.

Schema-only. No data seed. FORCE ROW LEVEL SECURITY is applied
during upgrade, so an in-migration INSERT with no tenant context
would be rejected by the RLS policy (see 0060_egress_events for the
same rationale). Existing tenants get catalogues via
_seed_default_governance_catalogues(tenant_id) called from
provisioning (new tenants) or a one-off CLI command (existing
tenants). That seed lands at Phase 10.3a Session 3.

governance_members is NOT in AUDITED_TABLES (D15): the row itself
carries the history (term_start, term_end, status, removed_at,
removed_reason, plus created_at/updated_at from TimestampMixin).
Semantic D15 events (governance.appointed / .removed / .expired /
.sod_overridden) are deferred -- audit_log has no event_code column,
and encoding them would require either an audit_log schema change
(global chain -- out of scope) or a 4th table (contradicts D12's
"three tables"). Debt recorded at 10.3a close.

Down-migration drops all three tables; indexes + policies drop with
them. Order: governance_members first (FK to users), then catalogues
(no FK dependencies between catalogues).
"""
from alembic import op
import sqlalchemy as sa


revision = "0062_governance_structure"
down_revision = "0061_loan_collaterals"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def _apply_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table_name}_tenant_isolation ON {table_name} "
        f"USING ({_USING})"
    )


def upgrade() -> None:
    # --- position_catalogue (D3) ---
    op.create_table(
        "position_catalogue",
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column(
            "requires_board_membership", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_officer", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_standard", sa.Boolean(), nullable=False,
            server_default=sa.text("true"),
        ),
    )

    # --- body_catalogue (D4) ---
    op.create_table(
        "body_catalogue",
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("min_size", sa.Integer(), nullable=False),
        sa.Column("max_size", sa.Integer(), nullable=False),
        sa.Column("quorum_size", sa.Integer(), nullable=False),
        sa.Column("term_years", sa.Integer(), nullable=False),
        sa.Column(
            "requires_tenant_config", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("jurisdiction", sa.String(20), nullable=True),
    )

    # --- governance_members (D2, D12) ---
    op.create_table(
        "governance_members",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("body_code", sa.String(40), nullable=False),
        sa.Column("position_code", sa.String(40), nullable=False),
        sa.Column(
            "person_user_id", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("term_start", sa.Date(), nullable=False),
        sa.Column("term_end", sa.Date(), nullable=True),
        sa.Column(
            "status", sa.String(20), nullable=False,
            server_default=sa.text("'ACTIVE'"),
        ),
        sa.Column("appointment_source", sa.String(20), nullable=False),
        sa.Column("removed_reason", sa.String(40), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','EXPIRED','REMOVED','RESIGNED')",
            name="ck_governance_members_status",
        ),
        sa.CheckConstraint(
            "appointment_source IN "
            "('ELECTED','CO_OPTED','EX_OFFICIO','CASUAL_VACANCY')",
            name="ck_governance_members_appointment_source",
        ),
        sa.CheckConstraint(
            "removed_reason IS NULL OR removed_reason IN "
            "('term-end','resignation','removal-by-GM','removal-by-Registrar',"
            "'death','disqualification','disciplinary')",
            name="ck_governance_members_removed_reason",
        ),
        sa.CheckConstraint(
            "status = 'ACTIVE' OR term_end IS NOT NULL",
            name="ck_governance_members_term_end_when_not_active",
        ),
    )

    # --- indexes (D12 query patterns + SoD checks + expiry scan) ---
    op.create_index(
        "ix_governance_members_tenant_body_status",
        "governance_members", ["tenant_id", "body_code", "status"],
    )
    op.create_index(
        "ix_governance_members_tenant_person_status",
        "governance_members", ["tenant_id", "person_user_id", "status"],
    )
    op.create_index(
        "ix_governance_members_tenant_term_end",
        "governance_members", ["tenant_id", "term_end"],
    )
    # Partial unique: prevents two simultaneous ACTIVE terms on the same
    # body for the same person (D12 + ADR-0057 R1 C4).
    op.create_index(
        "ix_governance_members_active_unique",
        "governance_members",
        ["tenant_id", "body_code", "person_user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # --- RLS ---
    _apply_rls("position_catalogue")
    _apply_rls("body_catalogue")
    _apply_rls("governance_members")


def downgrade() -> None:
    op.drop_table("governance_members")
    op.drop_table("body_catalogue")
    op.drop_table("position_catalogue")