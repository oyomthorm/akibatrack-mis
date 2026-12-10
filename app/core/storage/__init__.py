"""Document storage (ADR-0022).

Public surface:

  - ``get_store()`` — the app's configured ``DocumentStore``.
  - ``build_key(tenant_id, member_id, kind, content_type)`` — the
    canonical key layout, a pure function.
  - ``register_dev_storage_routes(app)`` — mounts the
    ``/__dev_storage__/...`` routes when the backend is ``local``.
  - ``ObjectInfo``, ``DocumentStore``, and the exception hierarchy.

Backends:

  - ``s3`` — ``S3DocumentStore``. Production and staging.
  - ``local`` — ``LocalDocumentStore``. Dev and test.

Selected by ``current_app.config["DOCUMENT_STORE_BACKEND"]``.
"""

from __future__ import annotations

import hmac
from pathlib import Path
from uuid import uuid4

from flask import current_app

from .base import (
    DocumentStore,
    DocumentStoreError,
    ObjectInfo,
    ObjectNotFound,
    ObjectTooLarge,
)

__all__ = [
    "DocumentStore",
    "DocumentStoreError",
    "ObjectInfo",
    "ObjectNotFound",
    "ObjectTooLarge",
    "build_key",
    "extension_for_content_type",
    "get_store",
    "register_dev_storage_routes",
]


# ---------------------------------------------------------------------------
# Key format (ADR-0022 §D2)
# ---------------------------------------------------------------------------


_EXTENSION_BY_CONTENT_TYPE = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "application/pdf": "pdf",
}


def extension_for_content_type(content_type: str) -> str:
    """Return the filename extension for a MIME type.

    Unknown types get ``bin``. The caller has already validated the
    MIME type against the per-kind allow-list; this is presentation.
    """
    return _EXTENSION_BY_CONTENT_TYPE.get(
        (content_type or "").lower(),
        "bin",
    )


def build_key(
    tenant_id: int,
    member_id: int,
    kind: str,
    content_type: str,
    uuid_hex: str | None = None,
) -> str:
    """Build the storage key for a member document.

    Format:

        tenant/<tenant_id>/member/<member_id>/<kind>/<uuid>.<ext>

    Pure. No database, no request context.
    """
    tid = int(tenant_id)
    mid = int(member_id)
    if tid <= 0 or mid <= 0:
        raise ValueError("tenant_id and member_id must be positive")

    safe_kind = (kind or "other").strip().lower()
    if not safe_kind.replace("_", "").isalnum():
        raise ValueError(f"invalid kind: {kind!r}")

    token = uuid_hex or uuid4().hex
    ext = extension_for_content_type(content_type)
    return f"tenant/{tid}/member/{mid}/{safe_kind}/{token}.{ext}"


# ---------------------------------------------------------------------------
# Store factory
# ---------------------------------------------------------------------------


def get_store() -> DocumentStore:
    """Return the app's configured store, cached on ``app.extensions``."""
    cached = current_app.extensions.get("document_store")
    if cached is not None:
        return cached

    backend = current_app.config.get(
        "DOCUMENT_STORE_BACKEND",
        "local",
    )

    if backend == "s3":
        from .s3 import S3DocumentStore

        bucket = current_app.config.get("MEMBER_DOCS_BUCKET")
        if not bucket:
            raise RuntimeError("MEMBER_DOCS_BUCKET must be set when " "DOCUMENT_STORE_BACKEND='s3'")
        store = S3DocumentStore(
            bucket=bucket,
            region=current_app.config.get("MEMBER_DOCS_REGION"),
            endpoint_url=current_app.config.get(
                "MEMBER_DOCS_ENDPOINT_URL",
            ),
        )
    elif backend == "local":
        from .local import LocalDocumentStore

        root = Path(current_app.instance_path) / "member_documents"
        secret = current_app.config.get("SECRET_KEY", "dev-secret")
        store = LocalDocumentStore(root=root, secret=secret)
    else:
        raise RuntimeError(f"Unknown DOCUMENT_STORE_BACKEND: {backend!r}")

    current_app.extensions["document_store"] = store
    return store


# ---------------------------------------------------------------------------
# Dev storage routes
# ---------------------------------------------------------------------------


def register_dev_storage_routes(app) -> None:
    """Mount the local-backend HTTP routes.

    Only registered when ``DOCUMENT_STORE_BACKEND='local'``. In every
    other environment this function returns without doing anything.
    Idempotent — a second call is a no-op.
    """
    if app.config.get("DOCUMENT_STORE_BACKEND") != "local":
        return
    if getattr(app, "_dev_storage_routes_installed", False):
        return
    app._dev_storage_routes_installed = True

    import time

    from flask import abort, request
    from flask_login import login_required

    from .local import sign_dev_url

    def _sign(method, key, expires, content_type=""):
        return sign_dev_url(
            app.config.get("SECRET_KEY", "dev-secret"),
            method,
            key,
            expires,
            content_type,
        )

    @app.route(
        "/__dev_storage__/put/<path:key>",
        methods=["PUT"],
        endpoint="_dev_storage_put",
    )
    @login_required
    def _dev_put(key):
        expires = request.args.get("expires", type=int)
        content_type = request.args.get("ct", "")
        sig = request.args.get("sig", "")

        if not expires or expires < int(time.time()):
            abort(403)
        expected = _sign("PUT", key, expires, content_type)
        if not hmac.compare_digest(sig, expected):
            abort(403)

        data = request.get_data()
        if not data:
            abort(400)

        store = get_store()
        store.write_bytes(key, data, content_type)
        return "", 204

    @app.route(
        "/__dev_storage__/get/<path:key>",
        methods=["GET"],
        endpoint="_dev_storage_get",
    )
    @login_required
    def _dev_get(key):
        expires = request.args.get("expires", type=int)
        sig = request.args.get("sig", "")

        if not expires or expires < int(time.time()):
            abort(403)
        expected = _sign("GET", key, expires)
        if not hmac.compare_digest(sig, expected):
            abort(403)

        store = get_store()
        try:
            data, content_type = store.read_bytes(key)
        except ObjectNotFound:
            abort(404)

        return (
            data,
            200,
            {"Content-Type": content_type},
        )

    # ------------------------------------------------------------------
    # CSRF exemption.
    #
    # These routes impersonate S3 presigned URLs. An S3 presigned PUT
    # does not carry a CSRF token — the AWS signature is the
    # authentication. The dev equivalent signs with SECRET_KEY and
    # covers method, key, expiry, and content type. CSRF is redundant
    # and, worse, unworkable: the browser's `fetch()` call in
    # static/js/upload.js cannot produce the app's CSRF token for a
    # URL that points at "storage".
    #
    # Only the PUT route needs this (GET is a safe method and CSRF
    # does not apply).
    # ------------------------------------------------------------------
    from app.extensions import csrf as _csrf

    _csrf.exempt(_dev_put)
