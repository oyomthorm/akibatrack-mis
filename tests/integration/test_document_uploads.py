"""Service-level tests for document uploads (Phase 2 Part 5).

Exercises ``DocumentService`` against the local storage backend and
the real database. No HTTP client, no templates.

The ``LocalDocumentStore`` is used directly to simulate the browser's
PUT to a presigned URL. In production that PUT goes straight to S3.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.storage import (
    ObjectNotFound,
    build_key,
    get_store,
)
from app.core.storage.local import LocalDocumentStore
from app.core.tenancy.context import clear_all, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import (
    Beneficiary,
    Member,
    MemberDocument,
    NextOfKin,
)
from app.tenants.members.services.document_service import (
    DOCUMENT_KIND_LIMITS,
    DocumentError,
    DocumentService,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean(app):
    def _wipe_db():
        from app.core.tenancy.context import set_platform_admin

        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            db.session.query(MemberDocument).delete()
            db.session.query(Beneficiary).delete()
            db.session.query(NextOfKin).delete()
            db.session.query(Member).delete()
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            clear_all()

    def _wipe_storage():
        root = Path(app.instance_path) / "member_documents"
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)

    with app.app_context():
        _wipe_db()
        _wipe_storage()
    yield
    with app.app_context():
        _wipe_db()
        _wipe_storage()


@pytest.fixture
def tb(app, tenant):
    """Return ``{tenant_id, branch_id}`` with a live branch."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="Headquarters",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        return {"tenant_id": tenant["id"], "branch_id": b.id}


@pytest.fixture
def member(db_session, tb):
    from app.platform.tenants.models import Tenant

    t = db.session.get(Tenant, tb["tenant_id"])
    set_tenant(t)
    return MemberService.create(
        tenant_id=tb["tenant_id"],
        actor_id=None,
        data={
            "first_name": "Doc",
            "last_name": "Tester",
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "phone": "0772123456",
            "branch_id": tb["branch_id"],
        },
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _simulate_upload(key: str, data: bytes, content_type: str) -> None:
    """Write directly to the local store, simulating the browser PUT."""
    store = get_store()
    assert isinstance(store, LocalDocumentStore), "tests assume the local backend"
    store.write_bytes(key, data, content_type)


def _upload(member, kind, content_type, size=100):
    res = DocumentService.presign(
        member=member,
        kind=kind,
        content_type=content_type,
        size_bytes=size,
    )
    _simulate_upload(res["key"], b"\x00" * size, content_type)
    return DocumentService.complete(
        member=member,
        key=res["key"],
        checksum_sha256="a" * 64,
        actor_id=None,
    )


# ---------------------------------------------------------------------------
# presign
# ---------------------------------------------------------------------------


def test_presign_returns_key_url_expiry(db_session, tb, member):
    res = DocumentService.presign(
        member=member,
        kind="photo",
        content_type="image/jpeg",
        size_bytes=1000,
    )
    assert set(res.keys()) == {"key", "url", "expires_in"}
    assert res["key"].startswith(f"tenant/{tb['tenant_id']}/member/{member.id}/photo/")
    assert res["url"].startswith("/__dev_storage__/put/")
    assert res["expires_in"] == 15 * 60


def test_presign_rejects_unknown_kind(db_session, tb, member):
    with pytest.raises(DocumentError) as exc:
        DocumentService.presign(
            member=member,
            kind="passport",
            content_type="image/png",
            size_bytes=100,
        )
    assert exc.value.code == "invalid_kind"


def test_presign_rejects_bad_mime(db_session, tb, member):
    with pytest.raises(DocumentError) as exc:
        DocumentService.presign(
            member=member,
            kind="photo",
            content_type="application/pdf",
            size_bytes=100,
        )
    assert exc.value.code == "invalid_content_type"


def test_presign_rejects_oversized(db_session, tb, member):
    over = DOCUMENT_KIND_LIMITS["photo"] + 1
    with pytest.raises(DocumentError) as exc:
        DocumentService.presign(
            member=member,
            kind="photo",
            content_type="image/jpeg",
            size_bytes=over,
        )
    assert exc.value.code == "size_exceeds_limit"


def test_presign_rejects_zero_size(db_session, tb, member):
    with pytest.raises(DocumentError) as exc:
        DocumentService.presign(
            member=member,
            kind="photo",
            content_type="image/jpeg",
            size_bytes=0,
        )
    assert exc.value.code == "invalid_size"


# ---------------------------------------------------------------------------
# complete
# ---------------------------------------------------------------------------


def test_complete_records_row(db_session, tb, member):
    res = DocumentService.presign(
        member=member,
        kind="photo",
        content_type="image/jpeg",
        size_bytes=512,
    )
    _simulate_upload(res["key"], b"\x00" * 512, "image/jpeg")

    doc = DocumentService.complete(
        member=member,
        key=res["key"],
        checksum_sha256="b" * 64,
        actor_id=None,
    )
    assert doc.id is not None
    assert doc.kind == "photo"
    assert doc.mime_type == "image/jpeg"
    assert doc.size_bytes == 512
    assert doc.checksum_sha256 == "b" * 64
    assert doc.deleted_at is None


def test_complete_rejects_missing_object(db_session, tb, member):
    res = DocumentService.presign(
        member=member,
        kind="photo",
        content_type="image/jpeg",
        size_bytes=100,
    )
    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key=res["key"],
            checksum_sha256="a" * 64,
            actor_id=None,
        )
    assert exc.value.code == "object_not_found"


def test_complete_rejects_bad_checksum(db_session, tb, member):
    res = DocumentService.presign(
        member=member,
        kind="photo",
        content_type="image/jpeg",
        size_bytes=100,
    )
    _simulate_upload(res["key"], b"\x00" * 100, "image/jpeg")

    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key=res["key"],
            checksum_sha256="not-a-checksum",
            actor_id=None,
        )
    assert exc.value.code == "invalid_checksum"


def test_complete_rejects_duplicate(db_session, tb, member):
    res = DocumentService.presign(
        member=member,
        kind="photo",
        content_type="image/jpeg",
        size_bytes=100,
    )
    _simulate_upload(res["key"], b"\x00" * 100, "image/jpeg")

    DocumentService.complete(
        member=member,
        key=res["key"],
        checksum_sha256="a" * 64,
        actor_id=None,
    )
    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key=res["key"],
            checksum_sha256="c" * 64,
            actor_id=None,
        )
    assert exc.value.code == "duplicate_key"


def test_complete_rejects_cross_tenant_key(db_session, tb, member):
    foreign = build_key(
        tenant_id=tb["tenant_id"] + 999,
        member_id=member.id,
        kind="photo",
        content_type="image/jpeg",
    )
    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key=foreign,
            checksum_sha256="a" * 64,
            actor_id=None,
        )
    assert exc.value.code == "key_tenant_mismatch"


def test_complete_rejects_cross_member_key(db_session, tb, member):
    foreign = build_key(
        tenant_id=tb["tenant_id"],
        member_id=member.id + 999,
        kind="photo",
        content_type="image/jpeg",
    )
    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key=foreign,
            checksum_sha256="a" * 64,
            actor_id=None,
        )
    assert exc.value.code == "key_member_mismatch"


def test_complete_rejects_malformed_key(db_session, tb, member):
    with pytest.raises(DocumentError) as exc:
        DocumentService.complete(
            member=member,
            key="not/a/valid/key",
            checksum_sha256="a" * 64,
            actor_id=None,
        )
    assert exc.value.code == "invalid_key"


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


def test_delete_soft_deletes_and_removes_object(
    db_session,
    tb,
    member,
):
    doc = _upload(member, "photo", "image/jpeg")
    key = doc.s3_key

    DocumentService.delete(doc)

    assert doc.deleted_at is not None
    raw = db.session.get(MemberDocument, doc.id)
    assert raw is not None
    assert raw.deleted_at is not None

    store = get_store()
    with pytest.raises(ObjectNotFound):
        store.head(key)


def test_list_for_member_excludes_deleted(db_session, tb, member):
    _upload(member, "photo", "image/jpeg")
    _upload(member, "signature", "image/png")

    docs = DocumentService.list_for_member(member)
    assert len(docs) == 2

    DocumentService.delete(docs[0])
    docs = DocumentService.list_for_member(member)
    assert len(docs) == 1


# ---------------------------------------------------------------------------
# presign_download
# ---------------------------------------------------------------------------


def test_presign_download_returns_url(db_session, tb, member):
    doc = _upload(member, "photo", "image/jpeg")
    url = DocumentService.presign_download(doc)
    assert url.startswith("/__dev_storage__/get/")
    assert doc.s3_key in url


# ---------------------------------------------------------------------------
# Per-kind limits are honored end-to-end
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,content_type",
    [
        ("nin_card", "application/pdf"),
        ("photo", "image/jpeg"),
        ("signature", "image/png"),
        ("other", "application/pdf"),
    ],
)
def test_upload_round_trip_per_kind(
    db_session,
    tb,
    member,
    kind,
    content_type,
):
    doc = _upload(member, kind, content_type, size=128)
    assert doc.kind == kind
    assert doc.mime_type == content_type
    assert doc.size_bytes == 128
