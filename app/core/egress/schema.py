"""Egress event schema (ADR-0055 D4, R1).

One row per outbound HTTP/HTTPS call made through the egress wrapper.
Tenant-scoped with standard RLS. Not hash-chained; if tamper-evidence
becomes a regulatory requirement, add a daily Merkle root to audit_log
(ADR-0055 Consequences).

Location: ADR-0055 D3 puts this under app/core/egress/ (cohesive with
the wrapper — the sole writer). Existing tenant-scoped models live in
app/tenants/<domain>/models.py; see R1 sub-point 4 for rationale.
"""

from __future__ import annotations

from ...extensions import db
from ..models.base import TenantMixin, TimestampMixin


class EgressEvent(db.Model, TimestampMixin, TenantMixin):
    """One outbound HTTP/HTTPS call (ADR-0055 D4, types per R1).

    user_id is intentionally not a FK — must survive user deletion as
    an audit artifact (ADR-0051 member_dsr_requests precedent).
    body_sha256 is VARCHAR(64) per codebase convention (User.phone_hash),
    not CHAR — functionally identical, stylistically consistent.
    """

    __tablename__ = "egress_events"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id = db.Column(db.BigInteger, nullable=True, index=True)
    task_id = db.Column(db.String(64), nullable=True)
    request_id = db.Column(db.String(64), nullable=True)
    method = db.Column(db.String(8), nullable=False)
    host = db.Column(db.String(255), nullable=False)
    path = db.Column(db.String(512), nullable=False)
    status_code = db.Column(db.Integer, nullable=True)
    duration_ms = db.Column(db.Integer, nullable=False)
    bytes_sent = db.Column(db.BigInteger, nullable=True)
    bytes_received = db.Column(db.BigInteger, nullable=True)
    body_sha256 = db.Column(db.String(64), nullable=True)
    auth_present = db.Column(db.Boolean, nullable=False, default=False)
    error_class = db.Column(db.String(64), nullable=True)

    __table_args__ = (
        db.Index("ix_egress_events_created", db.text("created_at DESC")),
        db.Index("ix_egress_events_host_created", "host", db.text("created_at DESC")),
        db.Index("ix_egress_events_tenant_created", "tenant_id", db.text("created_at DESC")),
        db.Index("ix_egress_events_tenant_user", "tenant_id", "user_id"),
    )

    def __repr__(self):
        return f"<EgressEvent {self.method} {self.host}{self.path} " f"status={self.status_code}>"
