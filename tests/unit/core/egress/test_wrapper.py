"""Egress wrapper tests (ADR-0055 D12; 8 cases).

Each DB-touching test uses the `egress_on` fixture, which:
  - sets EGRESS_ENABLED=true (D11 default is false in test)
  - pushes app.app_context() (app fixture yields outside one)
  - re-establishes tenant context (seed_user sets it inside its own
    context; some tests need it fresh for the write's RLS GUC)
"""

from unittest.mock import patch

import pytest

from app.core.egress import delete, get, post, put, request
from app.core.egress.context import EgressContextMissing
from app.core.egress.schema import EgressEvent
from app.core.tenancy.context import clear_all, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant


class _FakeResponse:
    def __init__(self, status_code=200, headers=None):
        self.status_code = status_code
        self.headers = headers if headers is not None else {"Content-Length": "0"}

    def json(self):
        return {"ok": True}


def _row_dict(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


@pytest.fixture
def egress_on(app, seed_user, monkeypatch):
    """Enable egress + push app context + set tenant context."""
    monkeypatch.setenv("EGRESS_ENABLED", "true")
    with app.app_context():
        t = Tenant.query.filter_by(slug="acme").first()
        set_tenant(t)
        yield t


def test_post_writes_row(egress_on):
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse(status_code=200)
        post("https://api.example.com/send", data={"msg": "hi"})

    db.session.expire_all()
    rows = db.session.query(EgressEvent).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.method == "POST"
    assert row.host == "api.example.com"
    assert row.path == "/send"
    assert row.status_code == 200
    assert row.duration_ms >= 0


def test_query_string_stripped(egress_on):
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse()
        post(
            "https://api.example.com/send?token=secret&phone=254700000000",
            data={},
        )

    db.session.expire_all()
    row = db.session.query(EgressEvent).first()
    assert row.path == "/send"
    assert "?" not in row.path
    assert "token" not in row.path
    assert "phone" not in row.path


def test_auth_header_value_never_stored(egress_on):
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse()
        post(
            "https://api.example.com/send",
            headers={
                "Authorization": "Bearer secret-token-xyz",
                "Accept": "application/json",
            },
            data={},
        )

    db.session.expire_all()
    row = db.session.query(EgressEvent).first()
    assert row.auth_present is True
    assert not hasattr(row, "headers")
    assert "secret-token-xyz" not in str(_row_dict(row))


def test_body_hashed_not_stored(egress_on):
    body = {"phone": "254700000000", "message": "hello"}
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse()
        post("https://api.example.com/send", data=body)

    db.session.expire_all()
    row = db.session.query(EgressEvent).first()
    assert row.body_sha256 is not None
    assert len(row.body_sha256) == 64
    assert not hasattr(row, "body")
    assert "254700000000" not in str(_row_dict(row))


def test_fail_open_on_db_error(egress_on):
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse(status_code=200)
        with patch.object(db.session, "commit", side_effect=Exception("db down")):
            response = post("https://api.example.com/send", data={})

    assert response.status_code == 200


def test_egress_context_missing_raises(app, monkeypatch):
    """D5: no tenant context → EgressContextMissing (not silent)."""
    monkeypatch.setenv("EGRESS_ENABLED", "true")
    clear_all()
    with app.app_context():
        with patch("app.core.egress.wrapper.requests.request") as mock_req:
            mock_req.return_value = _FakeResponse()
            with pytest.raises(EgressContextMissing):
                post("https://api.example.com/send", data={})


def test_all_five_methods_route_through(egress_on):
    with patch("app.core.egress.wrapper.requests.request") as mock_req:
        mock_req.return_value = _FakeResponse()
        get("https://api.example.com/a")
        post("https://api.example.com/b")
        put("https://api.example.com/c")
        delete("https://api.example.com/d")
        request("PATCH", "https://api.example.com/e")

    verbs = [c.args[0] for c in mock_req.call_args_list]
    assert verbs == ["GET", "POST", "PUT", "DELETE", "PATCH"]


def test_duration_captured(egress_on):
    import time as _t

    def slow(*args, **kwargs):
        _t.sleep(0.01)
        return _FakeResponse()

    with patch("app.core.egress.wrapper.requests.request", side_effect=slow):
        post("https://api.example.com/send", data={})

    db.session.expire_all()
    row = db.session.query(EgressEvent).first()
    assert row.duration_ms >= 10
