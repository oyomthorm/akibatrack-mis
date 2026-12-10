from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class AuditLog(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "audit_log"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("tenants.id"), index=True)
    user_id = db.Column(db.BigInteger)
    action = db.Column(db.String(60), nullable=False)
    entity = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(db.BigInteger)
    old_value = db.Column(db.Text)
    new_value = db.Column(db.Text)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))
    request_id = db.Column(db.String(64))
    prev_hash = db.Column(db.String(64))
    row_hash = db.Column(db.String(64), nullable=False)

    def __repr__(self):
        return f"<AuditLog {self.action} {self.entity}#{self.entity_id}>"
