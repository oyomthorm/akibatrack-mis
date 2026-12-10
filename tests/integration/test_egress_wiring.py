"""Verify the two call sites route through the egress wrapper (ADR-0055 D3).

These tests force EGRESS_ENABLED=true and assert:
  (a) the wrapper's terminal request fires with the right method
  (b) exactly one egress_events row is written with the expected host

The adapter tests in test_africastalking_adapter.py run with the wrapper
disabled (short-circuit path). These are the enabled-path complement.
"""

from unittest.mock import patch

import pytest

from app.core.egress.schema import EgressEvent
from app.core.tenancy.context import set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant


def _mock_response(status_code=200, json_data=None):
    class _R:
        def __init__(self, sc, jd):
            self.status_code = sc
            self._jd = jd
            self.headers = {}

        def json(self):
            return self._jd or {}

    return _R(status_code, json_data)


@pytest.fixture
def _egress_on(app, seed_user, monkeypatch):
    monkeypatch.setenv("EGRESS_ENABLED", "true")
    with app.app_context():
        t = Tenant.query.filter_by(slug="acme").first()
        set_tenant(t)
        yield t


def test_africastalking_routes_through_egress(_egress_on, app, monkeypatch):
    """The SMS adapter POST reaches egress_events when wrapper is enabled."""
    monkeypatch.setitem(app.config, "AFRICASTALKING_USERNAME", "u")
    monkeypatch.setitem(app.config, "AFRICASTALKING_API_KEY", "k")
    monkeypatch.setitem(app.config, "AFRICASTALKING_SENDER", "SACCO")

    resp = _mock_response(
        200,
        {
            "SMSMessageData": {
                "Recipients": [
                    {
                        "number": "+256700000000",
                        "status": "Success",
                        "messageId": "ATXid_x",
                        "cost": "UGX 30",
                    }
                ]
            }
        },
    )

    with app.app_context():
        with patch("app.core.egress.wrapper.requests.request", return_value=resp) as mock_req:
            from app.tenants.notifications.services.africastalking_adapter import (
                AfricaTalkingAdapter,
            )

            adapter = AfricaTalkingAdapter()
            result = adapter.send("+256700000000", "hello")

    assert result.ok is True
    assert mock_req.call_count == 1
    args, _kwargs = mock_req.call_args
    assert args[0] == "POST"

    db.session.expire_all()
    rows = db.session.query(EgressEvent).all()
    assert len(rows) == 1
    assert rows[0].method == "POST"
    assert "africastalking" in rows[0].host.lower()
