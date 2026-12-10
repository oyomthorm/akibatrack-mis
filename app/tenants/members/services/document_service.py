"""Member document lifecycle (ADR-0022).

The file bytes live in object storage; the database holds metadata
only. This module is the coordinator:

  - ``presign(member, kind, content_type, size_bytes)`` validates the
    request and returns a presigned PUT URL and a storage key.
  - ``complete(member, key, checksum_sha256, actor_id)`` verifies the
    object is in storage and records the ``MemberDocument`` row.
  - ``presign_download(doc)`` returns a presigned GET URL.
  - ``delete(doc)`` soft-deletes the row and removes the object.

Per-kind limits and MIME allow-lists come from ADR-0022 §D9 and are
module constants (``DOCUMENT_KIND_LIMITS``, ``DOCUMENT_KIND_MIMES``).

Checksum
--------
The client computes the SHA-256 of the file before upload and sends
it to ``complete``. The value is stored in
``MemberDocument.checksum_sha256``. Server-side recomputation
(matching ADR-0022 §D7) is a Phase 9 hardening task — the current
code trusts the storage layer's integrity plus the client hash. A
comment marks the follow-up.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from app.core.storage import (
    DocumentStoreError,
    ObjectNotFound,
    build_key,
    get_store,
)
from app.extensions import db
from app.tenants.members.models import (
    DOCUMENT_KINDS,
    MemberDocument,
)

# ADR-0022 §D9
DOCUMENT_KIND_LIMITS: dict[str, int] = {
    "nin_card": 5 * 1024 * 1024,
    "photo": 2 * 1024 * 1024,
    "signature": 1 * 1024 * 1024,
    "other": 10 * 1024 * 1024,
}

DOCUMENT_KIND_MIMES: dict[str, frozenset[str]] = {
    "nin_card": frozenset(
        {
            "image/jpeg",
            "image/png",
            "application/pdf",
        }
    ),
    "photo": frozenset({"image/jpeg", "image/png"}),
    "signature": frozenset({"image/jpeg", "image/png"}),
    "other": frozenset(
        {
            "image/jpeg",
            "image/png",
            "application/pdf",
        }
    ),
}

# ADR-0022 §D5
PRESIGN_TTL_SECONDS = 15 * 60


class DocumentError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Key parsing
# ---------------------------------------------------------------------------


def _parse_key(key: str) -> tuple[int, int, str]:
    """Parse ``tenant/<tid>/member/<mid>/<kind>/<uuid>.<ext>``.

    Raises ``DocumentError('invalid_key')`` on anything else.
    """
    if not isinstance(key, str):
        raise DocumentError("invalid_key")

    parts = key.split("/")
    if len(parts) != 6:
        raise DocumentError("invalid_key")
    if parts[0] != "tenant" or parts[2] != "member":
        raise DocumentError("invalid_key")

    try:
        tenant_id = int(parts[1])
        member_id = int(parts[3])
    except ValueError as exc:
        raise DocumentError("invalid_key") from exc

    kind = parts[4]
    if "." not in parts[5]:
        raise DocumentError("invalid_key")

    return tenant_id, member_id, kind


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class DocumentService:
    # -- presign ---------------------------------------------------------

    @classmethod
    def presign(
        cls,
        member,
        kind: str,
        content_type: str,
        size_bytes: int,
    ) -> dict:
        """Validate and return ``{key, url, expires_in}``."""
        kind = (kind or "").strip().lower()
        if kind not in DOCUMENT_KINDS:
            raise DocumentError(
                "invalid_kind",
                f"Unknown document kind: {kind!r}",
            )

        ct = (content_type or "").strip().lower()
        if ct not in DOCUMENT_KIND_MIMES[kind]:
            raise DocumentError(
                "invalid_content_type",
                f"{kind} documents may not be {ct or 'empty'}",
            )

        try:
            size = int(size_bytes)
        except (TypeError, ValueError) as exc:
            raise DocumentError(
                "invalid_size",
                "size_bytes must be an integer",
            ) from exc

        if size <= 0:
            raise DocumentError("invalid_size", "size_bytes must be positive")
        if size > DOCUMENT_KIND_LIMITS[kind]:
            limit_mb = DOCUMENT_KIND_LIMITS[kind] // (1024 * 1024)
            raise DocumentError(
                "size_exceeds_limit",
                f"{kind} documents may not exceed {limit_mb} MB",
            )

        key = build_key(
            tenant_id=int(member.tenant_id),
            member_id=int(member.id),
            kind=kind,
            content_type=ct,
        )

        store = get_store()
        try:
            url = store.presign_put(
                key,
                content_type=ct,
                ttl_seconds=PRESIGN_TTL_SECONDS,
            )
        except DocumentStoreError as exc:
            raise DocumentError(
                "storage_error",
                str(exc),
            ) from exc

        return {
            "key": key,
            "url": url,
            "expires_in": PRESIGN_TTL_SECONDS,
        }

    # -- complete --------------------------------------------------------

    @classmethod
    def complete(
        cls,
        member,
        key: str,
        checksum_sha256: str,
        actor_id: int | None,
    ) -> MemberDocument:
        """Verify the object exists and record the row.

        Raises ``DocumentError`` on any mismatch. The caller is
        responsible for the transaction boundary; this method commits.
        """
        tenant_id, member_id, kind = _parse_key(key)

        if tenant_id != int(member.tenant_id):
            raise DocumentError(
                "key_tenant_mismatch",
                "Key belongs to a different tenant.",
            )
        if member_id != int(member.id):
            raise DocumentError(
                "key_member_mismatch",
                "Key belongs to a different member.",
            )
        if kind not in DOCUMENT_KINDS:
            raise DocumentError("invalid_kind")

        checksum = (checksum_sha256 or "").strip().lower()
        if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
            raise DocumentError(
                "invalid_checksum",
                "checksum_sha256 must be 64 hex characters.",
            )

        # Reject a duplicate completion before touching storage.
        existing = (
            db.session.query(MemberDocument).filter(MemberDocument.s3_key == key).one_or_none()
        )
        if existing is not None:
            raise DocumentError(
                "duplicate_key",
                "This upload has already been recorded.",
            )

        store = get_store()
        try:
            info = store.head(key)
        except ObjectNotFound as exc:
            raise DocumentError(
                "object_not_found",
                "Uploaded file could not be found in storage.",
            ) from exc
        except DocumentStoreError as exc:
            raise DocumentError("storage_error", str(exc)) from exc

        if info.size_bytes > DOCUMENT_KIND_LIMITS[kind]:
            # Delete the oversized object before reporting.
            with contextlib.suppress(Exception):
                store.delete(key)
            raise DocumentError(
                "size_exceeds_limit",
                "Uploaded file exceeds the per-kind limit.",
            )

        if info.content_type not in DOCUMENT_KIND_MIMES[kind]:
            with contextlib.suppress(Exception):
                store.delete(key)
            raise DocumentError(
                "invalid_content_type",
                f"Stored content type is not allowed for {kind}.",
            )

        # TODO (Phase 9): recompute the SHA-256 from the stored object
        # and compare against ``checksum``. The ADR-0022 §D7 design
        # calls for the server-side check; the current code stores
        # the client-provided value and trusts the storage layer.

        doc = MemberDocument(
            tenant_id=int(member.tenant_id),
            member_id=int(member.id),
            kind=kind,
            s3_key=key,
            mime_type=info.content_type,
            size_bytes=info.size_bytes,
            checksum_sha256=checksum,
            uploaded_by=int(actor_id) if actor_id is not None else None,
            uploaded_at=datetime.now(UTC),
        )
        db.session.add(doc)
        db.session.commit()
        return doc

    # -- read ------------------------------------------------------------

    @classmethod
    def get(cls, doc_id: int) -> MemberDocument | None:
        return db.session.get(MemberDocument, int(doc_id))

    @classmethod
    def list_for_member(cls, member) -> list[MemberDocument]:
        return [d for d in member.documents if d.deleted_at is None]

    # -- download --------------------------------------------------------

    @classmethod
    def presign_download(cls, doc: MemberDocument) -> str:
        store = get_store()
        try:
            return store.presign_get(
                doc.s3_key,
                ttl_seconds=PRESIGN_TTL_SECONDS,
            )
        except DocumentStoreError as exc:
            raise DocumentError("storage_error", str(exc)) from exc

    # -- delete ----------------------------------------------------------

    @classmethod
    def delete(cls, doc: MemberDocument) -> None:
        """Soft-delete the row and remove the object.

        A storage failure does not roll back the soft delete — the
        lifecycle rule (ADR-0022 §D6) will eventually clean up the
        object. Phase 7 will move the storage call to a Celery task;
        in Phase 2 it is synchronous.
        """
        doc.deleted_at = datetime.now(UTC)
        db.session.add(doc)
        db.session.commit()

        try:
            get_store().delete(doc.s3_key)
        except Exception:
            # Deliberately swallowed. The row is gone from the user's
            # perspective; the object is orphaned and lifecycle-handled.
            pass
