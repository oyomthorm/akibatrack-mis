"""Member, NextOfKin, Beneficiary, MemberDocument.

All four models are tenant-scoped, strict RLS (ADR-0002, ADR-0018).
Each declares `tenant_id` explicitly; `TenantMixin` supplies the
auto-stamp and auto-filter events but not the column itself.

Design decisions encoded here:
  - Member numbering:       ADR-0020
  - NIN validation / NIRA:  ADR-0021 (slot columns are present)
  - Document storage:       ADR-0022 (the file lives in S3; the row
                            holds metadata only)
  - Status workflow:        ADR-0023
"""

from __future__ import annotations

from sqlalchemy.dialects import postgresql

from ...core.models.base import (
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
)
from ...extensions import db

# Status values (ADR-0023 D1). Kept as a tuple so tests and forms
# can reference them without hard-coding.
MEMBER_STATUSES = (
    "draft",
    "pending_kyc",
    "active",
    "suspended",
    "exited",
    "deceased",
)

NIRA_STATUSES = (
    "pending",
    "verified",
    "failed",
    "unavailable",
)

DOCUMENT_KINDS = ("nin_card", "photo", "signature", "other")


class Member(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A member of the SACCO. RLS: strict."""

    __tablename__ = "members"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "member_no",
            name="uq_members_tenant_member_no",
        ),
        db.UniqueConstraint(
            "tenant_id",
            "nin_hash",
            name="uq_members_tenant_nin_hash",
        ),
        db.CheckConstraint(
            "status IN ('draft','pending_kyc','active'," "'suspended','exited','deceased')",
            name="ck_members_status",
        ),
        db.CheckConstraint(
            "nira_verification_status IS NULL OR "
            "nira_verification_status IN "
            "('pending','verified','failed','unavailable')",
            name="ck_members_nira_status",
        ),
        db.Index("ix_members_tenant", "tenant_id"),
        db.Index("ix_members_tenant_status", "tenant_id", "status"),
        db.Index(
            "ix_members_tenant_name",
            "tenant_id",
            "last_name",
            "first_name",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    # ADR-0020: MBR-YYYY-NNNNNN, unique per tenant, immutable.
    member_no = db.Column(db.String(15), nullable=False)
    legacy_member_no = db.Column(db.String(40), nullable=True)

    # Identity
    first_name = db.Column(db.String(60), nullable=False)
    middle_name = db.Column(db.String(60), nullable=True)
    last_name = db.Column(db.String(60), nullable=False)

    # ADR-0006 + ADR-0021: NIN stored encrypted, indexed via blind
    # hash. NULL until the member provides one.
    nin_enc = db.Column(db.LargeBinary, nullable=True)
    nin_hash = db.Column(db.String(64), nullable=True)

    # Phone: required, encrypted, blind-indexed.
    phone_enc = db.Column(db.LargeBinary, nullable=True)
    phone_hash = db.Column(db.String(64), nullable=True)

    email = db.Column(db.String(120), nullable=True)
    date_of_birth = db.Column(db.Date, nullable=True)
    gender = db.Column(db.String(20), nullable=True)
    address = db.Column(db.String(200), nullable=True)

    # Organisation
    branch_id = db.Column(
        db.BigInteger,
        db.ForeignKey("branches.id"),
        nullable=False,
    )
    photo_doc_id = db.Column(
        db.BigInteger,
        db.ForeignKey("member_documents.id"),
        nullable=True,
    )
    signature_doc_id = db.Column(
        db.BigInteger,
        db.ForeignKey("member_documents.id"),
        nullable=True,
    )

    # ADR-0023: status workflow
    status = db.Column(db.String(20), nullable=False, default="draft")
    status_reason = db.Column(db.String(200), nullable=True)

    joined_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )

    # ADR-0021 D4: NIRA slot. Populated only from Phase 8 onwards.
    nira_verified_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )
    nira_verified_name = db.Column(db.String(200), nullable=True)
    nira_verification_status = db.Column(db.String(20), nullable=True)
    nira_verification_reason = db.Column(db.String(200), nullable=True)

    # Relationships
    next_of_kin = db.relationship(
        "NextOfKin",
        back_populates="member",
        cascade="all, delete-orphan",
    )
    beneficiaries = db.relationship(
        "Beneficiary",
        back_populates="member",
        cascade="all, delete-orphan",
    )
    documents = db.relationship(
        "MemberDocument",
        back_populates="member",
        foreign_keys="MemberDocument.member_id",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Member {self.member_no} " f"{self.first_name} {self.last_name}>"

    @property
    def full_name(self) -> str:
        parts = [self.first_name, self.middle_name, self.last_name]
        return " ".join(p for p in parts if p)


class NextOfKin(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A member's next of kin. RLS: strict."""

    __tablename__ = "next_of_kin"
    __table_args__ = (
        db.Index("ix_next_of_kin_tenant", "tenant_id"),
        db.Index("ix_next_of_kin_member", "tenant_id", "member_id"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
    )

    full_name = db.Column(db.String(120), nullable=False)
    relationship = db.Column(db.String(40), nullable=False)
    phone_enc = db.Column(db.LargeBinary, nullable=True)
    phone_hash = db.Column(db.String(64), nullable=True)
    address = db.Column(db.String(200), nullable=True)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)

    member = db.relationship("Member", back_populates="next_of_kin")


class Beneficiary(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A member's beneficiary. RLS: strict.

    `share_percent` across all live beneficiaries of one member must
    sum to 100; enforced at the service layer (ADR-0023).
    """

    __tablename__ = "beneficiaries"
    __table_args__ = (
        db.CheckConstraint(
            "share_percent > 0 AND share_percent <= 100",
            name="ck_beneficiaries_share_percent",
        ),
        db.Index("ix_beneficiaries_tenant", "tenant_id"),
        db.Index("ix_beneficiaries_member", "tenant_id", "member_id"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
    )

    full_name = db.Column(db.String(120), nullable=False)
    relationship = db.Column(db.String(40), nullable=False)
    phone_enc = db.Column(db.LargeBinary, nullable=True)
    phone_hash = db.Column(db.String(64), nullable=True)
    share_percent = db.Column(db.Numeric(5, 2), nullable=False)

    member = db.relationship("Member", back_populates="beneficiaries")


class MemberDocument(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """Document metadata. The file lives in object storage (ADR-0022).

    RLS: strict.
    """

    __tablename__ = "member_documents"
    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('nin_card','photo','signature','other')",
            name="ck_member_documents_kind",
        ),
        db.Index("ix_member_documents_tenant", "tenant_id"),
        db.Index("ix_member_documents_member", "tenant_id", "member_id"),
        db.Index(
            "ix_member_documents_kind",
            "tenant_id",
            "member_id",
            "kind",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
    )

    kind = db.Column(db.String(30), nullable=False)
    s3_key = db.Column(db.String(255), nullable=False, unique=True)
    mime_type = db.Column(db.String(80), nullable=False)
    size_bytes = db.Column(db.BigInteger, nullable=False)
    checksum_sha256 = db.Column(db.String(64), nullable=False)

    uploaded_by = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    uploaded_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )

    member = db.relationship(
        "Member",
        back_populates="documents",
        foreign_keys=[member_id],
    )


# ---------------------------------------------------------------------------
# DSR — Data Subject Rights (ADR-0051, Phase 9.2a)
#
# Neither class inherits TimestampMixin: the ADR (D2/D5) defines
# `requested_at` / `sealed_at` as semantic timestamps, not the generic
# created/updated pair. Neither inherits SoftDeleteMixin: escrow rows are
# permanent within their retention window; DSR requests are audit artifacts.
# ---------------------------------------------------------------------------


class MemberPiiEscrow(db.Model, TenantMixin):
    """Sealed PII for erased members. RLS: strict. ADR-0051 D5."""

    __tablename__ = "member_pii_escrow"
    __table_args__ = (
        db.CheckConstraint(
            "retain_until >= " "((sealed_at + INTERVAL '10 years') AT TIME ZONE 'UTC')::date",
            name="ck_member_pii_escrow_retention_floor",
        ),
        db.Index("ix_member_pii_escrow_tenant_id", "tenant_id"),
        db.Index("ix_member_pii_escrow_original_member_id", "original_member_id"),
        db.Index(
            "ix_member_pii_escrow_tenant_retain_until",
            "tenant_id",
            "retain_until",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Deliberately NOT a FK to members: the escrow must survive any
    # future hard-delete of the member row (ADR-0051 D5).
    original_member_id = db.Column(db.BigInteger, nullable=False)
    sealed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    retain_until = db.Column(db.Date, nullable=False)
    # pgcrypto(pgp_sym_encrypt(json, tenant_key)) - ADR-0006 pattern.
    pii_blob = db.Column(postgresql.BYTEA, nullable=False)
    access_log = db.Column(
        postgresql.JSONB,
        nullable=False,
        server_default=db.text("'[]'::jsonb"),
    )


class MemberDsrRequest(db.Model, TenantMixin):
    """DSR request log. RLS: strict. ADR-0051 D2."""

    __tablename__ = "member_dsr_requests"
    __table_args__ = (
        db.CheckConstraint(
            "request_kind IN ('export','erase')",
            name="ck_member_dsr_requests_kind",
        ),
        db.CheckConstraint(
            "status IN ('pending','completed','rejected')",
            name="ck_member_dsr_requests_status",
        ),
        db.Index(
            "ix_member_dsr_requests_tenant_requested",
            "tenant_id",
            "requested_at",
            "request_kind",
        ),
        db.Index("ix_member_dsr_requests_member", "member_id"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="RESTRICT"),
        nullable=False,
    )
    request_kind = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    requested_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    # Deliberately NOT a FK to users: the actor id must survive user
    # deletion as an audit artifact (ADR-0051 D11). Auto-trigger leaves
    # this NULL.
    requested_by_user_id = db.Column(db.BigInteger, nullable=True)
    reason = db.Column(db.Text, nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # ADR-0058 D4: distinct second-actor approval of DSR critical-path
    # op (erase or export). requested_by_user_id is the initiator;
    # this column is the sign-off. Nullable for historical rows;
    # new rows require both at the service layer. Not an FK: the
    # approver id must survive user deletion as an audit artifact
    # (ADR-0051 D11 precedent).
    approved_by_user_id = db.Column(db.BigInteger, nullable=True)
    escrow_id = db.Column(
        db.BigInteger,
        db.ForeignKey("member_pii_escrow.id", ondelete="SET NULL"),
        nullable=True,
    )
