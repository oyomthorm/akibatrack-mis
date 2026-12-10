"""Cash session models.

Two tables, tenant-scoped, strict RLS (ADR-0002, ADR-0018).
Introduced in Phase 3 (migration `0020_cash`).

Design decisions encoded here (ADR-0027):

  - `CashSession` — one drawer per teller per day. Status is
    `open` while the teller works; `closed` after a normal count;
    `force_closed` if a manager closed it on the teller's behalf.

  - `CashSession.opening_denominations` / `closing_denominations`
    — the physical count, as `{"20000": 25, "10000": 50, ...}`.
    The amount columns are the sums; the JSONB is the evidence.

  - `CashSession.variance` — `closing_amount - expected_amount`.
    Zero on the happy path. Negative for a short drawer.

  - `CashSession.variance_reason` — required when variance != 0.
    The DB check enforces this exact rule: NULL reason is allowed
    when `variance IS NULL` (session open) or `variance = 0` (happy
    path), and required only when the variance is non-zero.

  - `CashSession.variance_approved_by` — set when
    ``abs(variance) > TenantConfig.settings.cash_variance_tolerance``.
    The approver cannot be the teller (§D3).

  - `CashMovement` — a cash fact, not a GL fact. The GL entry for
    the underlying transaction (deposit, withdrawal, share purchase)
    was posted when that transaction happened. The movement records
    that the cash passed through *this* drawer, which is what makes
    ``expected_closing`` computable.
"""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import JSONB

from ...core.models.base import (
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
)
from ...extensions import db

SESSION_STATUSES = ("open", "closed", "force_closed")
MOVEMENT_KINDS = ("in", "out")


#: UGX denominations in current circulation, descending. Used by the
#: close form and for validation of the JSONB blobs on the session.
CASH_DENOMINATIONS = (
    50000,
    20000,
    10000,
    5000,
    2000,
    1000,
    500,
    200,
    100,
)


class CashSession(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A teller's cash drawer, one per day. RLS: strict.

    Partial unique index at the DB level: at most one `open` session
    per `(tenant_id, teller_id)` at a time. Enforced by the service
    via a `SELECT ... FOR UPDATE` on the teller's open session; the
    index is the safety net.
    """

    __tablename__ = "cash_sessions"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('open', 'closed', 'force_closed')",
            name="ck_cash_sessions_status",
        ),
        db.CheckConstraint(
            "opening_amount >= 0",
            name="ck_cash_sessions_opening_amount_nonneg",
        ),
        db.CheckConstraint(
            "closing_amount IS NULL OR closing_amount >= 0",
            name="ck_cash_sessions_closing_amount_nonneg",
        ),
        # Reason is required only when the variance is non-zero.
        # ADR-0027 §D2: the happy path (variance = 0) closes without
        # a reason. The check must not reject that case.
        db.CheckConstraint(
            "(variance IS NULL) OR (variance = 0) " "OR (variance_reason IS NOT NULL)",
            name="ck_cash_sessions_variance_reason_present",
        ),
        db.CheckConstraint(
            "(status = 'open') OR (closed_at IS NOT NULL)",
            name="ck_cash_sessions_closed_at_present",
        ),
        db.CheckConstraint(
            "(status <> 'force_closed') OR (force_close_reason IS NOT NULL)",
            name="ck_cash_sessions_force_close_reason",
        ),
        db.Index("ix_cash_sessions_tenant", "tenant_id"),
        db.Index(
            "ix_cash_sessions_tenant_teller",
            "tenant_id",
            "teller_id",
        ),
        db.Index(
            "ix_cash_sessions_tenant_status",
            "tenant_id",
            "status",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    teller_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False,
    )
    branch_id = db.Column(
        db.BigInteger,
        db.ForeignKey("branches.id"),
        nullable=False,
    )

    opened_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )
    opening_amount = db.Column(
        db.Numeric(18, 2),
        nullable=False,
    )
    opening_denominations = db.Column(
        JSONB,
        nullable=False,
        default=dict,
    )

    closed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )
    closing_amount = db.Column(
        db.Numeric(18, 2),
        nullable=True,
    )
    closing_denominations = db.Column(
        JSONB,
        nullable=True,
    )
    expected_amount = db.Column(
        db.Numeric(18, 2),
        nullable=True,
    )
    variance = db.Column(
        db.Numeric(18, 2),
        nullable=True,
    )
    variance_reason = db.Column(db.String(500), nullable=True)
    variance_approved_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    variance_approved_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        default="open",
    )
    force_close_reason = db.Column(db.String(500), nullable=True)

    teller = db.relationship("User", foreign_keys=[teller_id], lazy="joined")
    branch = db.relationship("Branch", lazy="joined")
    movements = db.relationship(
        "CashMovement",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="CashMovement.posted_at",
    )

    def __repr__(self) -> str:
        return f"<CashSession teller={self.teller_id} " f"status={self.status}>"


class CashMovement(db.Model, TimestampMixin, TenantMixin):
    """One physical cash movement through a drawer. RLS: strict.

    Not a GL posting. The GL entry for the underlying transaction was
    written when that transaction happened (ADR-0028 §D1). This row
    records that the cash passed through a specific teller's drawer,
    which is what makes the session's `expected_closing` computable.
    """

    __tablename__ = "cash_movements"
    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('in', 'out')",
            name="ck_cash_movements_kind",
        ),
        db.CheckConstraint(
            "amount > 0",
            name="ck_cash_movements_amount_positive",
        ),
        db.Index("ix_cash_movements_tenant", "tenant_id"),
        db.Index(
            "ix_cash_movements_session_posted",
            "tenant_id",
            "session_id",
            "posted_at",
        ),
        db.Index(
            "ix_cash_movements_source",
            "tenant_id",
            "source_kind",
            "source_id",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    session_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cash_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )

    kind = db.Column(db.String(10), nullable=False)
    amount = db.Column(db.Numeric(18, 2), nullable=False)

    posted_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    # Provenance: links the movement to the transaction that caused
    # it. e.g. `savings.deposit` + the savings_transactions.id.
    source_kind = db.Column(db.String(40), nullable=True)
    source_id = db.Column(db.BigInteger(), nullable=True)

    notes = db.Column(db.Text, nullable=True)

    session = db.relationship(
        "CashSession",
        back_populates="movements",
    )

    def __repr__(self) -> str:
        return f"<CashMovement {self.kind} {self.amount} " f"session={self.session_id}>"
