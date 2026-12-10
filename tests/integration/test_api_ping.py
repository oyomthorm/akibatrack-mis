"""GET /api/v1/ping - Phase 8.3 smoke test.

The endpoint has been registered since Phase 0 but was shadowed by
the public-set gate in app/__init__.py:405. Pre-auth /api/v1 traffic
needs an explicit public-set entry. Confirmed reachable after the
ADR-0050 R8.4 fix.
"""


def test_api_v1_ping_returns_ok(app, tenant, client):
    """Bare GET /api/v1/ping: no tenant header, no ?__tenant=, no auth.

    The `tenant` fixture is included so standard conftest wipes run;
    the request itself deliberately omits ?__tenant= to exercise the
    no-tenant path that was 404-ing before the R8.4 fix.
    """
    resp = client.get("/api/v1/ping")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "api": "v1"}


def test_api_v1_ping_in_url_map(app):
    """Regression guard: /ping must be registered in app.url_map.

    Before the fix (ADR-0050 R8.4), routes.py was shadowed by the
    routes/ package, so /ping was never registered despite the file
    appearing to define it. Asserting presence catches any future
    package-shadowing regression.
    """
    rules = [r for r in app.url_map.iter_rules() if r.endpoint == "api_v1.ping"]
    assert len(rules) == 1, f"expected 1 /ping rule, got {len(rules)}"
    assert rules[0].rule == "/api/v1/ping"
