"""Unit tests for AfricaTalkingAdapter (ADR-0049, Phase 7.2).

HTTP is mocked at the requests.request boundary (the egress wrapper's
terminal call). Never hits the network.
"""

import os
from unittest.mock import patch

import pytest

from app.tenants.notifications.services.africastalking_adapter import (
    AfricaTalkingAdapter,
    GatewayResponse,
)


@pytest.fixture
def configured(app):
    """Set credentials so is_configured() returns True."""
    app.config["AFRICASTALKING_USERNAME"] = "test_user"
    app.config["AFRICASTALKING_API_KEY"] = "test_key"
    app.config["AFRICASTALKING_SENDER"] = "SACCO"
    yield
    app.config["AFRICASTALKING_USERNAME"] = None
    app.config["AFRICASTALKING_API_KEY"] = None
    app.config["AFRICASTALKING_SENDER"] = None


@pytest.fixture(autouse=True)
def _egress_off(monkeypatch):
    """Force EGRESS_ENABLED=false (wrapper short-circuits to requests.request).

    ADR-0055 D11 defaults false in test, but a shell env leak could set
    it true. Forcing false keeps the mock target (requests.request)
    stable and prevents EgressContextMissing from a no-tenant adapter test.
    """
    monkeypatch.setenv("EGRESS_ENABLED", "false")
    yield


def _mock_response(status_code=200, json_data=None):
    class _R:
        def __init__(self, sc, jd):
            self.status_code = sc
            self._jd = jd

        def json(self):
            return self._jd

    return _R(status_code, json_data or {})


def test_not_configured_returns_error(app):
    app.config["AFRICASTALKING_USERNAME"] = None
    app.config["AFRICASTALKING_API_KEY"] = None
    with app.app_context():
        adapter = AfricaTalkingAdapter()
        assert adapter.is_configured() is False
        result = adapter.send("+256700000000", "hello")
    assert result.ok is False
    assert result.error_message == "gateway_not_configured"


def test_send_success(app, configured):
    resp = _mock_response(
        200,
        {
            "SMSMessageData": {
                "Recipients": [
                    {
                        "number": "+256700000000",
                        "status": "Success",
                        "messageId": "ATXid_abc123",
                        "cost": "UGX 30",
                    }
                ]
            }
        },
    )
    with app.app_context():
        with patch("requests.request", return_value=resp) as mock_post:
            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")
    assert result.ok is True
    assert result.message_id == "ATXid_abc123"
    assert result.http_status == 200
    assert mock_post.call_count == 1


def test_send_client_error(app, configured):
    resp = _mock_response(400, {"error": "bad"})
    with app.app_context():
        with patch("requests.request", return_value=resp):
            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")
    assert result.ok is False
    assert result.http_status == 400
    assert "client_error" in result.error_message


def test_send_server_error(app, configured):
    resp = _mock_response(503, {})
    with app.app_context():
        with patch("requests.request", return_value=resp):
            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")
    assert result.ok is False
    assert result.http_status == 503
    assert "server_error" in result.error_message


def test_send_timeout(app, configured):
    import requests

    with app.app_context():
        with patch(
            "requests.request",
            side_effect=requests.exceptions.Timeout("boom"),
        ):
            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")
    assert result.ok is False
    assert "http_error" in result.error_message
    assert "Timeout" in result.error_message


def test_send_recipient_status_not_success(app, configured):
    resp = _mock_response(
        200,
        {
            "SMSMessageData": {
                "Recipients": [
                    {
                        "number": "+256700000000",
                        "status": "InvalidPhoneNumber",
                        "messageId": None,
                    }
                ]
            }
        },
    )
    with app.app_context():
        with patch("requests.request", return_value=resp):
            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")
    assert result.ok is False
    assert result.error_message == "InvalidPhoneNumber"
