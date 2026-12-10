"""PWA asset routes (Phase 8.5a)."""

import json

import pytest

from app.conftest import use_tenant
from app.extensions import db


@pytest.fixture
def client(app):
    return app.test_client()


def _prime(client, tenant):
    client.get(f"/portal/login?__tenant={tenant['slug']}")


def test_manifest_ok(app, tenant, client):
    _prime(client, tenant)
    resp = client.get("/portal/manifest.json")
    assert resp.status_code == 200
    assert "manifest" in resp.content_type
    data = json.loads(resp.get_data(as_text=True))
    assert data["name"]
    assert data["short_name"]
    assert data["start_url"] == "/portal/login"
    assert data["display"] == "standalone"
    assert data["scope"] == "/portal/"
    assert len(data["icons"]) >= 2
    for icon in data["icons"]:
        assert icon["src"].startswith("/portal/static/")
        assert icon["type"] == "image/png"
        assert "sizes" in icon
    assert "no-cache" in resp.headers.get("Cache-Control", "")


def test_sw_ok(app, tenant, client):
    _prime(client, tenant)
    resp = client.get("/portal/sw.js")
    assert resp.status_code == 200
    assert "javascript" in resp.content_type
    body = resp.get_data(as_text=True)
    assert "self.addEventListener('install'" in body
    assert "self.addEventListener('fetch'" in body
    assert "CACHE_VERSION" in body
    cc = resp.headers.get("Cache-Control", "")
    assert "no-cache" in cc and "no-store" in cc
    assert resp.headers.get("Service-Worker-Allowed") == "/portal/"


def test_icons_exist(app, tenant, client):
    _prime(client, tenant)
    for size in (192, 512):
        resp = client.get(f"/portal/static/icon-{size}.png")
        assert resp.status_code == 200, f"icon-{size}.png missing"
        assert resp.content_type.startswith("image/png")
        assert resp.data[:8] == b"\x89PNG\r\n\x1a\n", f"icon-{size}.png not valid PNG"


def test_login_page_registers_sw(app, tenant, client):
    _prime(client, tenant)
    resp = client.get("/portal/login")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'rel="manifest"' in body
    assert "/portal/manifest.json" in body
    assert "serviceWorker" in body
    assert "/portal/sw.js" in body
    assert "scope: '/portal/'" in body


def test_portal_pwa_js_served(app, tenant, client):
    _prime(client, tenant)
    resp = client.get("/portal/static/portal-pwa.js")
    assert resp.status_code == 200
    assert "javascript" in resp.content_type
    body = resp.get_data(as_text=True)
    # Sanity-check the module ships the expected entry points.
    assert "window.SaccoPWA" in body
    assert "indexedDB.open" in body
    assert "attachLoanForm" in body
    assert "data-pwa-form" in body
    assert "idempotency_key" in body
    assert "no-cache" in resp.headers.get("Cache-Control", "")


def test_portal_pwa_drain_present(app, tenant, client):
    """Phase 8.5c: drain loop + online listener + 401-pending rule markers."""
    _prime(client, tenant)
    resp = client.get("/portal/static/portal-pwa.js")
    assert resp.status_code == 200
    assert "javascript" in resp.content_type
    body = resp.get_data(as_text=True)
    # Public API surface
    assert "drain: drain" in body
    # Trigger
    assert 'addEventListener("online"' in body
    # Loop semantics + auth-safety marker
    assert "MAX_DRAIN_ATTEMPTS" in body
    assert "resp.status === 401" in body
    assert "resp.status === 409" in body


def test_portal_loans_page_has_pwa_badge():
    """Phase 8.5d: loans.html source ships badge, offline banner, retry button."""
    import pathlib

    tpl = (
        pathlib.Path(__file__).resolve().parents[2]
        / "app"
        / "tenants"
        / "portal"
        / "templates"
        / "portal"
        / "loans.html"
    )
    body = tpl.read_text(encoding="utf-8")
    assert 'id="pwa-queue-badge"' in body
    assert 'id="pwa-offline-banner"' in body
    assert 'id="pwa-retry-btn"' in body
    assert "SaccoPWA.listQueue" in body
    assert "SaccoPWA.drain" in body
