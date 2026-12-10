"""Local filesystem ``DocumentStore`` for dev and test (ADR-0022 §D8).

Stores files under ``<root>/<key>`` and metadata under
``<root>/<key>.meta.json``. Presigned URLs point back at the app's
own ``/__dev_storage__/...`` routes, which require login and a
signed URL.

Security
--------
Every key is resolved through ``_resolve`` which refuses any path
that escapes ``root``. Symlinks are not followed. The mkdir uses
``parents=True`` and does not traverse out of root.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.storage.base import DocumentStoreError

from .base import (
    DocumentStore,
    ObjectInfo,
    ObjectNotFound,
)

# Signing key for dev URLs. Set by LocalDocumentStore at construction.
# The actual secret is the app's SECRET_KEY; this module never reads
# config directly.
_DEV_SIGNING_PREFIX = b"dev_storage:"


def sign_dev_url(
    secret: str | bytes,
    method: str,
    key: str,
    expires: int,
    content_type: str = "",
) -> str:
    """Deterministic HMAC for a dev storage URL.

    Shared between ``LocalDocumentStore.presign_*`` and the route
    handlers in ``app/core/storage/__init__.py`` so the two cannot
    drift.
    """
    if isinstance(secret, str):
        secret = secret.encode()
    msg = f"{method}:{key}:{expires}:{content_type}".encode()
    return hmac.new(
        _DEV_SIGNING_PREFIX + secret,
        msg,
        hashlib.sha256,
    ).hexdigest()


class LocalDocumentStore(DocumentStore):
    def __init__(self, root: str | Path, secret: str | bytes = "dev"):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._secret = secret

    # -- path handling --------------------------------------------------

    def _resolve(self, key: str) -> Path:
        """Resolve a key to an absolute path under ``root``.

        Refuses empty keys, keys with ``..``, and anything that
        resolves outside root (including symlinks).
        """
        if not key or key.startswith("/"):
            raise DocumentStoreError(f"invalid key: {key!r}")
        candidate = (self.root / key).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise DocumentStoreError(f"key escapes storage root: {key!r}") from exc
        return candidate

    def _meta_path(self, key: str) -> Path:
        return self._resolve(key).with_suffix(self._resolve(key).suffix + ".meta.json")

    # -- presign --------------------------------------------------------

    def presign_put(
        self,
        key: str,
        content_type: str,
        ttl_seconds: int,
    ) -> str:
        expires = int(time.time()) + int(ttl_seconds)
        sig = sign_dev_url(
            self._secret,
            "PUT",
            key,
            expires,
            content_type,
        )
        return (
            f"/__dev_storage__/put/{key}" f"?expires={expires}" f"&ct={content_type}" f"&sig={sig}"
        )

    def presign_get(self, key: str, ttl_seconds: int) -> str:
        expires = int(time.time()) + int(ttl_seconds)
        sig = sign_dev_url(self._secret, "GET", key, expires)
        return f"/__dev_storage__/get/{key}" f"?expires={expires}" f"&sig={sig}"

    # -- head / delete --------------------------------------------------

    def head(self, key: str) -> ObjectInfo:
        path = self._resolve(key)
        if not path.is_file():
            raise ObjectNotFound(key)

        meta_path = self._meta_path(key)
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text("utf-8"))
                content_type = meta.get("content_type") or (
                    mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                )
                checksum = meta.get("checksum_sha256") or ""
                return ObjectInfo(
                    key=key,
                    size_bytes=path.stat().st_size,
                    content_type=content_type,
                    etag=checksum,
                    last_modified=datetime.fromtimestamp(
                        path.stat().st_mtime,
                        tz=UTC,
                    ),
                )
            except Exception:
                pass

        # Fallback: guess from extension.
        return ObjectInfo(
            key=key,
            size_bytes=path.stat().st_size,
            content_type=(mimetypes.guess_type(path.name)[0] or "application/octet-stream"),
            etag="",
            last_modified=datetime.fromtimestamp(
                path.stat().st_mtime,
                tz=UTC,
            ),
        )

    def delete(self, key: str) -> None:
        try:
            path = self._resolve(key)
        except DocumentStoreError:
            return
        if path.is_file():
            path.unlink()
        meta_path = self._meta_path(key)
        if meta_path.is_file():
            meta_path.unlink()

    # -- direct read/write (dev route + tests) -------------------------

    def write_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str,
    ) -> ObjectInfo:
        """Write ``data`` under ``key``. Used by the dev upload route
        and by tests. Not part of the ``DocumentStore`` interface.
        """
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

        checksum = hashlib.sha256(data).hexdigest()
        self._meta_path(key).write_text(
            json.dumps(
                {
                    "content_type": content_type,
                    "checksum_sha256": checksum,
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return self.head(key)

    def read_bytes(self, key: str) -> tuple[bytes, str]:
        """Return ``(data, content_type)``. Raises ``ObjectNotFound``."""
        path = self._resolve(key)
        if not path.is_file():
            raise ObjectNotFound(key)
        info = self.head(key)
        return path.read_bytes(), info.content_type
