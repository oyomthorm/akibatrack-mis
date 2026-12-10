from ...extensions import db


class BaseService:
    """Common helpers for service classes."""

    @staticmethod
    def commit():
        db.session.commit()

    @staticmethod
    def flush():
        db.session.flush()

    @staticmethod
    def rollback():
        db.session.rollback()
