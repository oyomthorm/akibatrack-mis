"""JSON error envelope for /api/* (ADR-0050 R8.4, openapi.yaml Error)."""


def _error_body(resp):
    body = resp.get_json()
    assert body is not None, f"response body is not JSON: {resp.data[:300]!r}"
    assert "error" in body, f"missing 'error' key: {body!r}"
    err = body["error"]
    for k in ("code", "message", "request_id"):
        assert k in err, f"error envelope missing {k!r}: {err!r}"
    return err


def test_api_404_returns_json_envelope(app, tenant, client):
    resp = client.get("/api/v1/nonexistent")
    assert resp.status_code == 404
    assert resp.content_type.startswith("application/json")
    err = _error_body(resp)
    assert err["code"] == "not_found"
    assert err["request_id"] == resp.headers.get("X-Request-ID")


def test_api_405_returns_json_envelope(app, tenant, client):
    # /ping is GET-only; POST hits MethodNotAllowed -> our HTTPException
    # fallback (no dedicated 405 handler exists).
    resp = client.post("/api/v1/ping")
    assert resp.status_code == 405
    assert resp.content_type.startswith("application/json")
    err = _error_body(resp)
    assert err["code"] == "method_not_allowed"


def test_api_request_id_preserved_from_header(app, tenant, client):
    marker = "test-req-id-1234"
    resp = client.get("/api/v1/nonexistent", headers={"X-Request-ID": marker})
    assert resp.headers.get("X-Request-ID") == marker
    assert _error_body(resp)["request_id"] == marker


def test_html_404_still_renders_template(app, tenant, client):
    resp = client.get("/nonexistent")
    assert resp.status_code == 404
    assert resp.content_type.startswith("text/html"), f"expected HTML, got {resp.content_type}"
    assert b"<html" in resp.data.lower() or b"<!doctype" in resp.data.lower()


def test_api_ping_still_200(app, tenant, client):
    resp = client.get("/api/v1/ping")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "api": "v1"}
