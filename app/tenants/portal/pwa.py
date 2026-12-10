"""PWA asset routes (Phase 8.5a, ADR-0050 section 6).

Serves manifest.json, sw.js, and the app icons at conventional PWA
paths under /portal/. Public (no @login_required) so the browser can
install the app from the login page before any auth.

Service worker scope: /portal/ (default = script directory).
The SW caches the app shell on install. Offline IndexedDB queue
arrives in 8.5b; current SW is installability + cache-only.
"""

from pathlib import Path

from flask import send_from_directory

from .blueprint import bp

_STATIC_DIR = Path(__file__).parent / "static"


@bp.route("/manifest.json")
def manifest():
    resp = send_from_directory(
        _STATIC_DIR,
        "manifest.json",
        mimetype="application/manifest+json",
    )
    # Browsers cache manifests aggressively; force revalidation so
    # version bumps roll out on next load.
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/sw.js")
def service_worker():
    resp = send_from_directory(
        _STATIC_DIR,
        "sw.js",
        mimetype="text/javascript",
    )
    # Service workers must revalidate on every load so updates roll
    # out on the next page navigation.
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Service-Worker-Allowed"] = "/portal/"
    return resp


@bp.route("/static/portal-pwa.js")
def pwa_script():
    resp = send_from_directory(
        _STATIC_DIR,
        "portal-pwa.js",
        mimetype="text/javascript",
    )
    # Version-managed alongside sw.js; revalidate so updates roll out.
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/static/icon-192.png")
def icon_192():
    return send_from_directory(_STATIC_DIR, "icon-192.png")


@bp.route("/static/icon-512.png")
def icon_512():
    return send_from_directory(_STATIC_DIR, "icon-512.png")
