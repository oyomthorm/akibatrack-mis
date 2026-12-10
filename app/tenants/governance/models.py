"""Governance models (ADR-0057 D12, Phase 10.3a).

Three tenant-scoped tables:
  - PositionCatalogue  -- per-tenant position codes + metadata (D3)
  - BodyCatalogue      -- per-tenant body codes + jurisdiction (D4)
  - GovernanceMember   -- one row per term served (D2)

Note (ADR-0057 D2 vs D12): D2 describes a generalized tuple with
(entity_type, entity_id, ...) intended for future editions. D12's
authoritative SQL has only tenant_id. Implementation follows D12.
Groups continue on group_positions per D10/D13; moneylender deferred
per ADR-0053 D16.

Note (ADR-0057 D15): GovernanceMember is NOT in AUDITED_TABLES.
History is carried by the row itself (term_start, term_end, status,
removed_at, removed_reason, created_at, updated_at). Semantic audit
events are deferred (debt recorded at 10.3a close).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...core.models.base import TimestampMixin
from ...extensions import db


class PositionCatalogue(db.Model):
    __tablename__ = "position_catalogue"

    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    requires_board_membership: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_officer: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_standard: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )


class BodyCatalogue(db.Model):
    __tablename__ = "body_catalogue"

    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    min_size: Mapped[int] = mapped_column(Integer, nullable=False)
    max_size: Mapped[int] = mapped_column(Integer, nullable=False)
    quorum_size: Mapped[int] = mapped_column(Integer, nullable=False)
    term_years: Mapped[int] = mapped_column(Integer, nullable=False)
    requires_tenant_config: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    jurisdiction: Mapped[str | None] = mapped_column(String(20), nullable=True)


class GovernanceMember(db.Model, TimestampMixin):
    __tablename__ = "governance_members"

    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=False),
        primary_key=True,
    )
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    entity_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="SACCO",
        server_default=text("'SACCO'"),
    )
    entity_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    body_code: Mapped[str] = mapped_column(String(40), nullable=False)
    position_code: Mapped[str] = mapped_column(String(40), nullable=False)
    person_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    term_start: Mapped[dt.date] = mapped_column(Date, nullable=False)
    term_end: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
    )
    appointment_source: Mapped[str] = mapped_column(String(20), nullable=False)
    removed_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    removed_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        Index(
            "ix_governance_members_tenant_body_status",
            "tenant_id",
            "body_code",
            "status",
        ),
        Index(
            "ix_governance_members_tenant_person_status",
            "tenant_id",
            "person_user_id",
            "status",
        ),
        Index(
            "ix_governance_members_tenant_term_end",
            "tenant_id",
            "term_end",
        ),
        Index(
            "ix_governance_members_active_unique",
            "tenant_id",
            "body_code",
            "person_user_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        CheckConstraint(
            "entity_type IN ('SACCO','GROUP','MONEYLENDER')",
            name="ck_governance_members_entity_type",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','EXPIRED','REMOVED','RESIGNED')",
            name="ck_governance_members_status",
        ),
        CheckConstraint(
            "appointment_source IN " "('ELECTED','CO_OPTED','EX_OFFICIO','CASUAL_VACANCY')",
            name="ck_governance_members_appointment_source",
        ),
        CheckConstraint(
            "removed_reason IS NULL OR removed_reason IN "
            "('term-end','resignation','removal-by-GM','removal-by-Registrar',"
            "'death','disqualification','disciplinary')",
            name="ck_governance_members_removed_reason",
        ),
        CheckConstraint(
            "status = 'ACTIVE' OR term_end IS NOT NULL OR removed_at IS NOT NULL",
            name="ck_governance_members_termination_signal",
        ),
    )

    @property
    def person_username(self) -> str:
        """Resolve person_user_id -> username for display.

        Local import to avoid circular risk at model-load time.
        Returns "?" if the user has been deleted (FK RESTRICT should
        prevent this, but defensive).
        """
        from ..identity.models import User

        u = db.session.get(User, self.person_user_id)
        return u.username if u is not None else "?"
