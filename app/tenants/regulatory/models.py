"""SQLAlchemy models for the regulatory returns bounded context (ADR-0046).

Four tables, matching migration 0053_regulatory_returns:

- ReturnDefinition: catalogue of return types (D4, append-only versioned)
- Return: per (tenant, definition, period) return with JSONB body (D2)
- ReturnSubmission: append-only submission event rows (state model)
- ReturnFieldMapping: export field mapping rows (D7)

RLS (gate #3, commit 6c30d29):
- returns, return_submissions: strict TENANT_TABLES
- return_definitions, return_field_mappings: roles precedent, RLS disabled

State machine constants (RETURN_STATUSES, RETURN_CADENCES, RETURN_APPLIES_TO,
RETURN_EXPORT_FORMATS) live at module scope so the state machine (Phase 9
Part 1a service layer) can import them without duplication.

Naming decisions:
- Column period_close_id (FK target accounting_periods.id), per ADR-0046 D3
- PK uses sa.Identity(always=False), matching migration 0053. Peer models
  use bare db.BigInteger primary_key=True (SERIAL); this divergence is
  documented debt, not corrected here.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.core.models.base import TenantMixin, TimestampMixin
from app.extensions import db

# Ensure FK target modules are imported before mapper configuration runs.
from app.platform.tenants.models import Tenant  # noqa: F401
from app.tenants.accounting.models import AccountingPeriod  # noqa: F401
from app.tenants.identity.models import User  # noqa: F401

RETURN_STATUSES = ("draft", "ready_for_review", "approved", "submitted", "acknowledged")
RETURN_CADENCES = ("monthly", "quarterly", "annual")
RETURN_APPLIES_TO = ("sacco", "vsla", "moneylender", "both")
RETURN_EXPORT_FORMATS = ("csv", "pdf", "both")


class ReturnDefinition(db.Model, TimestampMixin):
    """Catalogue of return types (ADR-0046 D4).

    Append-only, versioned. A shape change requires a new row with
    version + 1 and active = false on the old row. Historical returns
    keep their FK to the now-inactive row.
    """

    __tablename__ = "return_definitions"
    __table_args__ = (
        db.Index(
            "ux_return_definitions_tenant_code_version",
            "tenant_id",
            "code",
            "version",
            unique=True,
            postgresql_where=sa.text("tenant_id IS NOT NULL"),
        ),
        db.Index(
            "ux_return_definitions_global_code_version",
            "code",
            "version",
            unique=True,
            postgresql_where=sa.text("tenant_id IS NULL"),
        ),
        db.Index("ix_return_definitions_tenant_id", "tenant_id"),
        db.Index("ix_return_definitions_code", "code"),
        db.CheckConstraint(
            "cadence IN ('monthly','quarterly','annual')",
            name="ck_return_definitions_cadence",
        ),
        db.CheckConstraint(
            "applies_to IN ('sacco','vsla','moneylender','both')",
            name="ck_return_definitions_applies_to",
        ),
        db.CheckConstraint(
            "version >= 1",
            name="ck_return_definitions_version_positive",
        ),
        db.CheckConstraint(
            "filing_window_days >= 1",
            name="ck_return_definitions_filing_window_positive",
        ),
    )

    id = db.Column(
        db.BigInteger,
        sa.Identity(always=False),
        primary_key=True,
    )
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    code = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    cadence = db.Column(db.String(16), nullable=False)
    applies_to = db.Column(
        db.String(16),
        nullable=False,
        server_default=sa.text("'sacco'"),
    )
    active = db.Column(
        db.Boolean,
        nullable=False,
        server_default=sa.text("true"),
    )
    version = db.Column(
        db.Integer,
        nullable=False,
        server_default=sa.text("1"),
    )
    effective_from = db.Column(db.Date, nullable=False)
    filing_window_days = db.Column(
        db.Integer,
        nullable=False,
        server_default=sa.text("15"),
    )

    def __repr__(self):
        return f"<ReturnDefinition {self.code} v{self.version}>"


class Return(db.Model, TimestampMixin, TenantMixin):
    """Per-(tenant, definition, period) return (ADR-0046 D2, D3)."""

    __tablename__ = "returns"
    __table_args__ = (
        db.Index(
            "ux_returns_current_revision",
            "tenant_id",
            "definition_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where=sa.text("superseded_by_return_id IS NULL"),
        ),
        db.Index("ix_returns_tenant_id", "tenant_id"),
        db.Index("ix_returns_tenant_status", "tenant_id", "status"),
        db.Index("ix_returns_definition_id", "definition_id"),
        db.Index("ix_returns_period_close", "period_close_id"),
        db.Index("ix_returns_supersedes", "supersedes_return_id"),
        db.Index("ix_returns_superseded_by", "superseded_by_return_id"),
        db.CheckConstraint(
            "status IN ('draft','ready_for_review','approved','submitted','acknowledged')",
            name="ck_returns_status",
        ),
        db.CheckConstraint(
            "status = 'draft' OR period_close_id IS NOT NULL",
            name="ck_returns_draft_no_close",
        ),
        db.CheckConstraint(
            "period_end >= period_start",
            name="ck_returns_date_order",
        ),
        db.CheckConstraint(
            "revision >= 1",
            name="ck_returns_revision_positive",
        ),
    )

    id = db.Column(
        db.BigInteger,
        sa.Identity(always=False),
        primary_key=True,
    )
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    definition_id = db.Column(
        db.BigInteger,
        db.ForeignKey("return_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    period_close_id = db.Column(
        db.BigInteger,
        db.ForeignKey("accounting_periods.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        server_default=sa.text("'draft'"),
    )
    body = db.Column(
        postgresql.JSONB,
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
        default=dict,
    )
    is_stale = db.Column(
        db.Boolean,
        nullable=False,
        server_default=sa.text("false"),
    )
    revision = db.Column(
        db.Integer,
        nullable=False,
        server_default=sa.text("1"),
    )
    supersedes_return_id = db.Column(
        db.BigInteger,
        db.ForeignKey("returns.id", ondelete="RESTRICT"),
        nullable=True,
    )
    superseded_by_return_id = db.Column(
        db.BigInteger,
        db.ForeignKey("returns.id", ondelete="RESTRICT"),
        nullable=True,
    )
    generated_at = db.Column(db.DateTime(timezone=True), nullable=True)
    generated_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at = db.Column(db.DateTime(timezone=True), nullable=True)

    definition = db.relationship("ReturnDefinition", lazy="select")
    period_close = db.relationship("AccountingPeriod", lazy="select")
    submissions = db.relationship(
        "ReturnSubmission",
        back_populates="return_",
        order_by="ReturnSubmission.submitted_at",
        lazy="select",
    )
    supersedes = db.relationship(
        "Return",
        foreign_keys=[supersedes_return_id],
        remote_side=[id],
        lazy="select",
    )
    superseded_by = db.relationship(
        "Return",
        foreign_keys=[superseded_by_return_id],
        remote_side=[id],
        lazy="select",
    )

    def __repr__(self):
        return f"<Return id={self.id} status={self.status}>"


class ReturnSubmission(db.Model, TimestampMixin, TenantMixin):
    """Append-only submission events for a Return (state model, D2)."""

    __tablename__ = "return_submissions"
    __table_args__ = (
        db.Index("ix_return_submissions_tenant_id", "tenant_id"),
        db.Index("ix_return_submissions_return_id", "return_id"),
        db.Index("ix_return_submissions_tenant_return", "tenant_id", "return_id"),
        db.CheckConstraint(
            "submitted_by <> approved_by",
            name="ck_return_submissions_maker_checker",
        ),
        db.CheckConstraint(
            "revision_at_submission >= 1",
            name="ck_return_submissions_revision_positive",
        ),
        db.CheckConstraint(
            "acknowledgement_ref IS NULL OR rejection_reason IS NULL",
            name="ck_return_submissions_not_both_ack_reject",
        ),
        db.CheckConstraint(
            "(acknowledgement_ref IS NULL) = (acknowledged_at IS NULL)",
            name="ck_return_submissions_ack_pair",
        ),
        db.CheckConstraint(
            "(rejection_reason IS NULL) = (rejected_at IS NULL)",
            name="ck_return_submissions_reject_pair",
        ),
    )

    id = db.Column(
        db.BigInteger,
        sa.Identity(always=False),
        primary_key=True,
    )
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    return_id = db.Column(
        db.BigInteger,
        db.ForeignKey("returns.id", ondelete="RESTRICT"),
        nullable=False,
    )
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=False)
    submitted_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approved_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    acknowledgement_ref = db.Column(db.String(120), nullable=True)
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    rejected_at = db.Column(db.DateTime(timezone=True), nullable=True)
    revision_at_submission = db.Column(db.Integer, nullable=False)

    return_ = db.relationship("Return", back_populates="submissions")

    def __repr__(self):
        return f"<ReturnSubmission id={self.id} return_id={self.return_id}>"


class ReturnFieldMapping(db.Model, TimestampMixin):
    """Export field mappings per return definition (ADR-0046 D7).

    Follows the roles precedent: system rows at tenant_id IS NULL,
    application queries select system vs tenant-specific rows per call
    site. RLS is disabled on this table by migration 0053 and by
    conftest._apply_rls().
    """

    __tablename__ = "return_field_mappings"
    __table_args__ = (
        db.Index(
            "ux_return_field_mappings_tenant",
            "tenant_id",
            "definition_id",
            "field_key",
            "export_format",
            unique=True,
            postgresql_where=sa.text("tenant_id IS NOT NULL"),
        ),
        db.Index(
            "ux_return_field_mappings_global",
            "definition_id",
            "field_key",
            "export_format",
            unique=True,
            postgresql_where=sa.text("tenant_id IS NULL"),
        ),
        db.Index("ix_return_field_mappings_tenant_id", "tenant_id"),
        db.Index("ix_return_field_mappings_definition_id", "definition_id"),
        db.CheckConstraint(
            "export_format IN ('csv','pdf','both')",
            name="ck_return_field_mappings_format",
        ),
        db.CheckConstraint(
            "export_order >= 0",
            name="ck_return_field_mappings_order_non_negative",
        ),
    )

    id = db.Column(
        db.BigInteger,
        sa.Identity(always=False),
        primary_key=True,
    )
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    definition_id = db.Column(
        db.BigInteger,
        db.ForeignKey("return_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    field_key = db.Column(db.String(200), nullable=False)
    export_label = db.Column(db.String(200), nullable=False)
    export_order = db.Column(db.Integer, nullable=False)
    export_format = db.Column(
        db.String(16),
        nullable=False,
        server_default=sa.text("'both'"),
    )
    active = db.Column(
        db.Boolean,
        nullable=False,
        server_default=sa.text("true"),
    )

    def __repr__(self):
        return f"<ReturnFieldMapping {self.field_key} order={self.export_order}>"
