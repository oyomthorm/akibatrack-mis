from flask import jsonify
from sqlalchemy import text

from ..extensions import db
from ..redis_client import redis_client
from .blueprint import bp


@bp.route("/live")
def live():
    return jsonify({"status": "ok"}), 200


@bp.route("/ready")
def ready():
    checks = {}
    try:
        db.session.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception as e:
        checks["db"] = f"fail: {e.__class__.__name__}"
    try:
        redis_client.raw().ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"fail: {e.__class__.__name__}"
    ok = all(v == "ok" for v in checks.values())
    return jsonify({"status": "ok" if ok else "fail", "checks": checks}), (200 if ok else 503)
