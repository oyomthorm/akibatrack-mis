from datetime import UTC, datetime, timedelta

from ....extensions import db
from ..models import UserSession


class SessionService:
    @staticmethod
    def record(user_id: int, tenant_id: int, jti: str, ip: str, ua: str):
        sess = UserSession(
            tenant_id=tenant_id,
            user_id=user_id,
            jti=jti,
            ip=ip,
            user_agent=(ua or "")[:250],
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db.session.add(sess)
        db.session.commit()
        return sess

    @staticmethod
    def revoke_all(user_id: int):
        UserSession.query.filter_by(user_id=user_id, revoked_at=None).update(
            {"revoked_at": datetime.now(UTC)}
        )
        db.session.commit()
