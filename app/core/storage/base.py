"""Document storage interface (ADR-0022).

A ``DocumentStore`` persists opaque byte blobs under string keys.
Concrete implementations differ in *where* the bytes live (S3, local
filesystem), but share the interface:

  - ``presign_put(key, content_type, ttl_seconds)`` returns a
    time-limited URL the caller can PUT bytes to.
  - ``presign_get(key, ttl_seconds)`` returns a URL for GET.
  - ``head(key)`` returns an ``ObjectInfo``, or raises
    ``ObjectNotFound``.
  - ``delete(key)`` removes the object. Idempotent.

Keys are opaque strings. The storage layer does not parse them. The
caller (``DocumentService``) builds them via ``build_key`` in this
package. The layout is fixed by ADR-0022 §D2:

    tenant/<tenant_id>/member/<member_id>/<kind>/<uuid>.<ext>

Security
--------
Storage backends must refuse keys that escape their root (path
traversal). This is a hard boundary in ``LocalDocumentStore`` and a
defence-in-depth measure in ``S3DocumentStore``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class DocumentStoreError(Exception):
    """Base for storage-layer errors."""


class ObjectNotFound(DocumentStoreError):
    """Raised by ``head`` and ``read_bytes`` when a key is absent."""


class ObjectTooLarge(DocumentStoreError):
    """Raised when a write exceeds the caller's declared limit."""


@dataclass(frozen=True)
class ObjectInfo:
    """Metadata for a stored object."""

    key: str
    size_bytes: int
    content_type: str
    etag: str
    last_modified: datetime | None = None


class DocumentStore(ABC):
    """The storage interface (ADR-0022 §D8)."""

    @abstractmethod
    def presign_put(
        self,
        key: str,
        content_type: str,
        ttl_seconds: int,
    ) -> str:
        """Return a time-limited URL for a PUT to ``key``."""

    @abstractmethod
    def presign_get(self, key: str, ttl_seconds: int) -> str:
        """Return a time-limited URL for a GET of ``key``."""

    @abstractmethod
    def head(self, key: str) -> ObjectInfo:
        """Return the object's metadata, or raise ``ObjectNotFound``."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete the object. Idempotent."""
