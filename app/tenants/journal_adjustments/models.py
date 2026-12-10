"""JournalAdjustment model (Phase 5 Part 3, ADR-0043).

Sibling of `app/tenants/accounting/` — a GL-touching module, not a
sub-package of accounting. The model still lives in the same
`db.metadata` and still has an FK to `journal_entries`; the Python
package boundary reflects the module boundary, not the database one.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import JSONB

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class JournalAdjustment(db.Model, TimestampMixin, TenantMixin):
    """Maker-checker review-queue row for a manual GL adjustment.

    The debit/credit *lines* live in `journal_lines` once posted; this
    table stages them as JSONB while the adjustment is in the review
    queue, so the approver can review what they're approving. On
    approve(), the staged lines are passed to `GLService.post` and the
    resulting JournalEntry id is recorded in `journal_entry_id`.

    Status transitions (enforced in `adjustment_service`, not the
    schema):

        draft             -> pending_approval -> posted
        pending_approval  -> rejected
        posted            -> voided

    `reason` is separate from `description` and NOT NULL: the audit
    question is "why was this adjustment made?" and that's not what
    the description answers.

    `reference` is UNIQUE per tenant — SACCOs number manual
    adjustments ("ADJ-2026-03-001") so a reviewer can cross-reference
    the paper trail. Duplicate references are a data-entry error.

    FKs use ON DELETE SET NULL, not CASCADE. Deleting a user must not
    delete the adjustment; deleting a journal entry leaves the row
    visible for the integrity alarm.
    """

    __tablename__ = "journal_adjustments"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('draft','pending_approval','posted','rejected','voided')",
            name="ck_journal_adjustments_status",
        ),
        db.CheckConstraint(
            "period_month BETWEEN 1 AND 12",
            name="ck_journal_adjustments_period_month",
        ),
        db.CheckConstraint(
            "period_year BETWEEN 2000 AND 2100",
            name="ck_journal_adjustments_period_year",
        ),
        db.CheckConstraint(
            "total_debit = total_credit",
            name="ck_journal_adjustments_balanced",
        ),
        db.CheckConstraint(
            "total_debit >= 0 AND total_credit >= 0",
            name="ck_journal_adjustments_amounts_nonneg",
        ),
        db.UniqueConstraint(
            "tenant_id",
            "reference",
            name="uq_journal_adjustments_tenant_reference",
        ),
        db.Index(
            "ix_journal_adjustments_tenant_status",
            "tenant_id",
            "status",
        ),
        db.Index(
            "ix_journal_adjustments_tenant_period",
            "tenant_id",
            "period_year",
            "period_month",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reference = db.Column(db.String(60), nullable=False)
    description = db.Column(db.Text, nullable=False)
    reason = db.Column(db.Text, nullable=False)
    period_year = db.Column(db.SmallInteger, nullable=False)
    period_month = db.Column(db.SmallInteger, nullable=False)
    total_debit = db.Column(db.Numeric(18, 2), nullable=False)
    total_credit = db.Column(db.Numeric(18, 2), nullable=False)
    # Staged DR/CR lines; format documented in migration 0041. Read at
    # approve() time and passed to GLService.post as-is (GLService
    # resolves `code` -> account_id).
    lines = db.Column(
        JSONB,
        nullable=False,
        default=list,
        server_default=db.text("'[]'::jsonb"),
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        default="draft",
        server_default="draft",
    )
    prepared_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    prepared_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=db.func.now(),
    )
    approved_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )
    rejection_reason = db.Column(db.Text, nullable=True)
    journal_entry_id = db.Column(
        db.BigInteger,
        db.ForeignKey("journal_entries.id", ondelete="SET NULL"),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<JournalAdjustment #{self.id} {self.reference} "
            f"{self.status} DR={self.total_debit}>"
        )
