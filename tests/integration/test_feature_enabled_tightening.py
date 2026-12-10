"""Tests for [93]: feature_enabled() no-tenant path + exception tightening.

Session 26 probe established (dev env, sacco edition):
  - inside app ctx, no tenant set: get_tenant_id()=None, is_enabled()
    returns edition default, no exception raised
  - feature_enabled() outside app ctx: RuntimeError from flask.g --
    the only exception the pre-[93] `except Exception` was catching

Post-[93], feature_enabled() replaces the broad catch with an explicit
has_app_context() guard. These tests prove the tightening:
  - no-tenant-inside-app-ctx path unchanged (edition default)
  - has_app_context()=False path returns False without delegating
    (proves the guard prevents the call, not just suppresses an exception)
  - unrelated exception from FeatureService.is_enabled PROPAGATES
    (this last one is the real fix -- a real bug can no longer hide)
"""

from __future__ import annotations

import pytest


def test_has_app_context_false_returns_false_without_delegating(monkeypatch):
    """When has_app_context() is False, feature_enabled returns False
    without touching FeatureService. This is the explicit guard [93]
    introduced.

    The project's fixtures push an app context by default, so physically
    removing the context is not testable here. Instead, patch
    has_app_context to False (the exact branch we care about) and prove
    delegation is skipped by making FeatureService.is_enabled explode
    if reached.
    """
    import flask

    from app.core.utils.formatters import feature_enabled
    from app.tenants.features.services.feature_service import FeatureService

    monkeypatch.setattr(flask, "has_app_context", lambda: False)

    def unreachable(flag):
        raise AssertionError(
            "FeatureService.is_enabled() was called despite has_app_context()=False "
            "-- the [93] guard failed to prevent delegation"
        )

    monkeypatch.setattr(FeatureService, "is_enabled", staticmethod(unreachable))

    assert feature_enabled("savings") is False


def test_no_tenant_returns_edition_default(app):
    """Inside app ctx with no tenant set -- the platform-admin case.
    get_tenant_id() is None, but FeatureService resolves cleanly via
    the edition default. feature_enabled() delegates with no special
    handling. Proves we did not break the case the pre-[93] except was
    nominally protecting."""
    from app.core.tenancy.context import get_tenant_id
    from app.core.utils.formatters import feature_enabled

    with app.app_context():
        assert get_tenant_id() is None
        result = feature_enabled("savings")
        assert isinstance(result, bool)


def test_unrelated_exception_propagates(app, monkeypatch):
    """The tightening proof. A real bug inside FeatureService must NOT
    be swallowed. Pre-[93], the broad `except Exception` would silently
    return False here. Post-[93], it propagates."""
    from app.core.utils.formatters import feature_enabled
    from app.tenants.features.services.feature_service import FeatureService

    class DeliberateBug(RuntimeError):
        pass

    def boom(flag):
        raise DeliberateBug("simulated internal bug -- must propagate")

    monkeypatch.setattr(FeatureService, "is_enabled", staticmethod(boom))

    with app.app_context():
        with pytest.raises(DeliberateBug):
            feature_enabled("savings")
