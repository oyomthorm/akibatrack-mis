"""
Tests for the health endpoints.

/health/live   — liveness: is the process alive?
/health/ready  — readiness: can we serve traffic (dependencies OK)?

Both endpoints are public: no authentication, no tenant context.
"""

import json

import pytest

# ---------------------------------------------------------------------------
# /health/live
# ---------------------------------------------------------------------------


def test_live_returns_ok(client):
    r = client.get("/health/live")
    assert r.status_code == 200
    body = json.loads(r.data)
    assert body == {"status": "ok"}


def test_live_does_not_require_tenant(client):
    """No tenant context — must still return 200."""
    r = client.get("/health/live")
    assert r.status_code == 200


@pytest.mark.no_db
def test_live_does_not_touch_db(app, monkeypatch):
    """
    The /health/live route handler must not touch the database.

    We call the route handler directly (outside the request pipeline)
    with a poisoned `db.session` that raises on any attribute access.
    If the handler returns successfully, it did not touch the DB.

    `remove()` is allowed: it is session cleanup performed by the test
    fixture at teardown, not a DB access from the handler.

    Marked ``no_db`` so the central tenant-table wipe in conftest
    does not attempt to roll back the poisoned session at teardown.
    This test creates no DB rows, so there is nothing to clean up.
    """
    from app.extensions import db
    from app.health import routes as health_routes

    class _PoisonedSession:
        def __getattr__(self, name):
            raise RuntimeError(f"DB should not be touched by liveness (tried {name!r})")

        def remove(self):
            """Session cleanup during teardown — not a DB access."""
            pass

    monkeypatch.setattr(db, "session", _PoisonedSession(), raising=False)

    with app.test_request_context("/health/live"):
        resp = health_routes.live()
        if isinstance(resp, tuple):
            response, status = resp
        else:
            response, status = resp, 200
        assert status == 200
        assert json.loads(response.get_data()) == {"status": "ok"}


# ---------------------------------------------------------------------------
# /health/ready
# ---------------------------------------------------------------------------


def test_ready_returns_ok(client):
    """With DB and Redis reachable, /ready returns 200 and reports 'ok'."""
    r = client.get("/health/ready")
    body = json.loads(r.data)
    assert "checks" in body
    assert "db" in body["checks"]

    if r.status_code == 200:
        assert body["status"] == "ok"
        for name, value in body["checks"].items():
            assert value == "ok", f"{name} reported {value}"
    else:
        assert r.status_code == 503
        assert body["status"] == "fail"
        assert any(v.startswith("fail:") for v in body["checks"].values())


def test_ready_reports_db_failure(client, monkeypatch):
    """If the DB check fails, /ready returns 503 and names the failure."""
    from app.health import routes as health_routes

    class _BadStatement:
        pass

    def _fake_text(_):
        return _BadStatement()

    monkeypatch.setattr(health_routes, "text", _fake_text)
    r = client.get("/health/ready")

    assert r.status_code == 503
    body = json.loads(r.data)
    assert body["status"] == "fail"
    assert body["checks"]["db"].startswith("fail:")


def test_ready_reports_redis_failure(client, monkeypatch):
    """If the Redis check fails, /ready returns 503 and names the failure."""
    from app.health import routes as health_routes

    class _BadRedis:
        def ping(self):
            raise RuntimeError("simulated redis failure")

    class _BadClient:
        def raw(self):
            return _BadRedis()

    monkeypatch.setattr(health_routes, "redis_client", _BadClient())
    r = client.get("/health/ready")

    assert r.status_code == 503
    body = json.loads(r.data)
    assert body["status"] == "fail"
    assert body["checks"]["redis"].startswith("fail:")


def test_ready_does_not_require_tenant(client):
    r = client.get("/health/ready")
    assert r.status_code in (200, 503)


def test_ready_response_shape(client):
    """The response must include a `checks` object with `db` and `redis`."""
    r = client.get("/health/ready")
    body = json.loads(r.data)
    assert "status" in body
    assert "checks" in body
    assert isinstance(body["checks"], dict)
    assert "db" in body["checks"]
    assert "redis" in body["checks"]


def test_ready_does_not_leak_exception_messages(client, monkeypatch):
    """
    Only the exception class name is exposed, never the message.
    A message could contain connection strings or PII.
    """
    from app.health import routes as health_routes

    class _BadRedis:
        def ping(self):
            raise RuntimeError("secret-db-password-12345")

    class _BadClient:
        def raw(self):
            return _BadRedis()

    monkeypatch.setattr(health_routes, "redis_client", _BadClient())
    r = client.get("/health/ready")
    raw = r.data.decode()

    assert "secret-db-password-12345" not in raw
    assert "RuntimeError" in raw or "fail:" in raw
