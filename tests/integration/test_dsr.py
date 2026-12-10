"""Sign-off tests for DSR endpoints (ADR-0051, Phase 9.2a).

Fixtures used from app/conftest.py: http_client (tenant_admin bound to
the tenant host), tenant (provisioned tenant), db_session.

The tests exercise the 9 sign-off cases from the ADR plus the R4
nullability relaxation and the R6 auto-erase proxy.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

pytestmark = [pytest.mark.usefixtures("http_client")]


def _branch_id(db_session, tenant):
    from app.tenants.organization.models import Branch

    branch = db_session.query(Branch).filter_by(tenant_id=tenant["id"]).first()
    if branch is None:
        branch = Branch(tenant_id=tenant["id"], name="Main", code="MAIN")
        db_session.add(branch)
        db_session.commit()
    return branch.id


def _make_member_with_pii(db_session, tenant):
    """Create an active member with NIN, phone, kin, benef, document."""
    from app.core.security.crypto import encrypt_sql
    from app.tenants.members.models import (
        Beneficiary,
        Member,
        MemberDocument,
        NextOfKin,
    )

    branch_id = _branch_id(db_session, tenant)
    member = Member(
        member_no="DSR-0001",
        first_name="Alice",
        middle_name="Wanjiru",
        last_name="Kamau",
        nin_enc=encrypt_sql("CM90012345ABCD"),
        nin_hash="ninhash-alice",
        phone_enc=encrypt_sql("+256700111222"),
        phone_hash="phonehash-alice",
        email="alice@example.com",
        address="1 Nile Ave, Kampala",
        date_of_birth=datetime(1985, 6, 15).date(),
        gender="female",
        branch_id=branch_id,
        status="active",
        joined_at=datetime.now(UTC),
    )
    db_session.add(member)
    db_session.flush()

    kin = NextOfKin(
        member_id=member.id,
        full_name="Bob Kin",
        relationship="Brother",
        phone_hash="phonehash-bob",
        is_primary=True,
    )
    ben = Beneficiary(
        member_id=member.id,
        full_name="Carol Ben",
        relationship="Sister",
        share_percent=100,
    )
    doc = MemberDocument(
        member_id=member.id,
        kind="nin_card",
        s3_key=f"tenant-{tenant['id']}/members/{member.id}/nin.pdf",
        mime_type="application/pdf",
        size_bytes=1024,
        checksum_sha256="0" * 64,
        uploaded_by=None,
        uploaded_at=datetime.now(UTC),
    )
    db_session.add_all([kin, ben, doc])
    db_session.commit()
    return member


# ---------------------------------------------------------------------------
# Sign-off cases 1-2: pseudonymization + NULL PII
# ---------------------------------------------------------------------------


def test_erase_pseudonymizes_and_nulls_pii(db_session, tenant):
    from app.tenants.members.models import Member
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    DsrService.erase(mid, actor_user_id=None, reason="test_case")

    db_session.expire_all()
    m = db_session.get(Member, mid)
    assert m.first_name == "Former"
    assert m.last_name == "Member"
    assert m.middle_name is None
    assert m.nin_enc is None
    assert m.nin_hash is None
    assert m.phone_enc is None
    assert m.phone_hash is None
    assert m.email is None
    assert m.address is None
    assert m.date_of_birth is None
    assert m.gender is None
    assert m.status == "exited"
    assert m.status_reason == "dsr_erasure"


# ---------------------------------------------------------------------------
# Sign-off case 3: documents gone; S3 delete attempted
# ---------------------------------------------------------------------------


def test_erase_deletes_documents_and_calls_s3(db_session, tenant):
    from app.tenants.members.models import MemberDocument
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id
    original_keys = [d.s3_key for d in member.documents]
    assert original_keys, "setup error: no documents to delete"

    mock_store = MagicMock()
    mock_store.delete = MagicMock()

    with patch(
        "app.tenants.members.services.dsr_service.get_store",
        return_value=mock_store,
    ):
        DsrService.erase(mid, actor_user_id=None, reason="test_docs")

    db_session.expire_all()
    remaining = db_session.query(MemberDocument).filter_by(member_id=mid).count()
    assert remaining == 0, "member_documents rows should be hard-deleted"

    deleted_keys = [call.args[0] for call in mock_store.delete.call_args_list]
    for key in original_keys:
        assert key in deleted_keys, f"S3 delete missing for {key}"


# ---------------------------------------------------------------------------
# Sign-off case 4: kin + beneficiaries gone
# ---------------------------------------------------------------------------


def test_erase_removes_kin_and_beneficiaries(db_session, tenant):
    from app.tenants.members.models import Beneficiary, NextOfKin
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    DsrService.erase(mid, actor_user_id=None, reason="test_kin")

    db_session.expire_all()
    assert db_session.query(NextOfKin).filter_by(member_id=mid).count() == 0
    assert db_session.query(Beneficiary).filter_by(member_id=mid).count() == 0


# ---------------------------------------------------------------------------
# Sign-off case 5: financial rows preserved
# ---------------------------------------------------------------------------


def test_erase_preserves_savings_transactions(db_session, tenant):
    """If the member has savings, those rows must be untouched."""
    from app.tenants.members.models import Member
    from app.tenants.members.services.dsr_service import DsrService
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    # Create a savings account + one transaction directly.
    branch_id = _branch_id(db_session, tenant)
    from app.tenants.savings.models import SavingsProduct

    product = db_session.query(SavingsProduct).first()
    if product is None:
        pytest.skip("no savings product seeded; savings FK check skipped")

    acct = SavingsAccount(
        member_id=mid,
        product_id=product.id,
        branch_id=branch_id,
        account_no=f"SAV-{mid}",
        balance=50000,
        status="active",
    )
    db_session.add(acct)
    db_session.flush()
    txn = SavingsTransaction(
        account_id=acct.id,
        amount=50000,
        kind="deposit",
        balance_after=50000,
        transaction_date=datetime.now(UTC),
    )
    db_session.add(txn)
    db_session.commit()
    acct_id = acct.id

    DsrService.erase(mid, actor_user_id=None, reason="test_savings")

    db_session.expire_all()
    assert db_session.query(SavingsTransaction).filter_by(account_id=acct_id).count() == 1
    a = db_session.get(SavingsAccount, acct_id)
    assert a.member_id == mid, "account FK must be preserved"
    assert float(a.balance) == 50000.0, "balance must be unchanged"


# ---------------------------------------------------------------------------
# Sign-off case 6: escrow row + decrypt
# ---------------------------------------------------------------------------


def test_erase_creates_escrow_row_and_retention(db_session, tenant):
    from app.tenants.members.models import MemberPiiEscrow
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    DsrService.erase(mid, actor_user_id=None, reason="test_escrow")

    db_session.expire_all()
    escrow = db_session.query(MemberPiiEscrow).filter_by(original_member_id=mid).one()
    assert escrow.retain_until >= escrow.sealed_at.date() + timedelta(days=3650)


# ---------------------------------------------------------------------------
# Sign-off case 7: DSR request row
# ---------------------------------------------------------------------------


def test_erase_creates_dsr_request_row(db_session, tenant):
    from app.tenants.members.models import MemberDsrRequest
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    DsrService.erase(mid, actor_user_id=None, reason="test_row")

    db_session.expire_all()
    rows = db_session.query(MemberDsrRequest).filter_by(member_id=mid, request_kind="erase").all()
    assert len(rows) == 1
    assert rows[0].status == "completed"
    assert rows[0].reason == "test_row"
    assert rows[0].requested_by_user_id is None
    assert rows[0].completed_at is not None


# ---------------------------------------------------------------------------
# Sign-off case 8: audit chain verifies after erase
# ---------------------------------------------------------------------------


def test_erase_preserves_audit_chain(db_session, tenant):
    from app.tenants.audit.services.audit_verifier import verify_global_chain
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    DsrService.erase(member.id, actor_user_id=None, reason="test_audit")

    result = verify_global_chain()
    assert result["ok"] is True, f"chain broken: {result}"


# ---------------------------------------------------------------------------
# Sign-off case 9: reason is required
# ---------------------------------------------------------------------------


def test_erase_requires_reason(db_session, tenant):
    from app.tenants.members.services.dsr_service import DsrError, DsrService

    member = _make_member_with_pii(db_session, tenant)

    with pytest.raises(DsrError) as exc_info:
        DsrService.erase(member.id, actor_user_id=None, reason="")
    assert exc_info.value.code == "reason_required"

    with pytest.raises(DsrError) as exc_info:
        DsrService.erase(member.id, actor_user_id=None, reason="   ")
    assert exc_info.value.code == "reason_required"


# ---------------------------------------------------------------------------
# R4: nullability verified
# ---------------------------------------------------------------------------


def test_pii_columns_nullable_for_erasure():
    from sqlalchemy import inspect

    from app.tenants.members.models import Member

    insp = inspect(Member)
    for col in ("phone_enc", "phone_hash", "date_of_birth", "gender"):
        assert insp.columns[col].nullable is True, f"{col} must be nullable"


# ---------------------------------------------------------------------------
# Auto-erase task: honors 90-day window and DSR-exists skip
# ---------------------------------------------------------------------------


def test_auto_erase_skips_recent_and_already_erased(db_session, tenant):
    from app.core.tenancy.context import tenant_context
    from app.tasks.dsr_tasks import auto_erase_exited_members
    from app.tenants.members.models import Member

    # Fresh member, exited TODAY -- should NOT be erased
    recent = _make_member_with_pii(db_session, tenant)
    recent.status = "exited"
    recent.updated_at = datetime.now(UTC)
    # Old exited member (100 days) with no DSR -- should be erased
    old = Member(
        member_no="DSR-0099",
        first_name="Old",
        last_name="Exit",
        branch_id=_branch_id(db_session, tenant),
        status="exited",
        joined_at=datetime.now(UTC) - timedelta(days=200),
        updated_at=datetime.now(UTC) - timedelta(days=100),
    )
    db_session.add(old)
    db_session.commit()
    old_id = old.id
    recent_id = recent.id

    auto_erase_exited_members()

    # The task clears the tenancy contextvars on entry and exit (it's
    # designed for Celery, where there is no ambient caller context;
    # see ADR-0051 R7). Re-establish platform-admin so we can read the
    # post-task results without the RLS policy hiding them.
    from app.core.tenancy.context import clear_all, set_platform_admin

    set_platform_admin(True)
    try:
        db_session.expire_all()
        r = db_session.get(Member, recent_id)
        o = db_session.get(Member, old_id)
        assert r is not None, "recent member should still exist"
        assert o is not None, "old member should still exist (erased, not deleted)"
        assert r.first_name != "Former", "recent exit must not be erased"
        assert o.first_name == "Former", "old exit must be erased"
    finally:
        clear_all()


# ---------------------------------------------------------------------------
# [59] regression: after_commit dispatch uses fresh session
# ---------------------------------------------------------------------------


def test_dsr_erase_dispatch_does_not_raise(app, db_session, caplog):
    """[59] regression: dispatch of a queued data.dsr_erasure event must
    not raise. Pre-fix, the rule body used scoped ``db.session`` while it
    was in SQLAlchemy's 'committed' state during after_commit, causing
    InvalidRequestError that engine.on_event caught and logged as ERROR.
    Post-fix, the rule uses ``ctx.session`` (fresh sibling Session opened
    by the after_commit hook in engine.py).

    No seeds needed: empty dataset (< 5 erasures) means rule returns None.
    Only assertion: no ERROR records emitted by app.core.anomaly.engine.
    """
    import logging

    caplog.set_level(logging.ERROR, logger="app.core.anomaly.engine")

    from app.core.anomaly import queue_anomaly_event

    queue_anomaly_event(
        "data.dsr_erasure",
        {"user_id": 99999, "member_id": 99999},
    )
    db_session.commit()

    anomalies = [r for r in caplog.records if "anomaly" in r.name and r.levelno >= logging.ERROR]
    assert not anomalies, "[59] regressed: after_commit dispatch raised -- " + " | ".join(
        r.getMessage() for r in anomalies
    )


# ---------------------------------------------------------------------------


# D3 sign-off: export payload shape and rules


# ---------------------------------------------------------------------------


def test_export_payload_shape(db_session, tenant):
    """D3: payload carries member, kin, benefs, docs, and every financial section."""
    from app.tenants.members.services.dsr_service import (
        _FINANCIAL_SECTIONS,
        DsrService,
    )

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    mock_store = MagicMock()
    mock_store.presign_get = MagicMock(return_value="https://example.test/signed")

    with patch(
        "app.tenants.members.services.dsr_service.get_store",
        return_value=mock_store,
    ):
        payload = DsrService.export(mid, actor_user_id=None)

    for key in ("exported_at", "member", "next_of_kin", "beneficiaries", "documents"):
        assert key in payload, f"missing top-level key: {key}"

    for section_name, _module_path, _class_name in _FINANCIAL_SECTIONS:
        assert section_name in payload, f"missing financial section: {section_name}"

    m = payload["member"]
    assert m["first_name"] == "Alice"
    assert m["last_name"] == "Kamau"
    assert m["nin_hash"] == "ninhash-alice"
    assert m["nin_enc_b64"] is not None

    assert len(payload["next_of_kin"]) == 1
    assert payload["next_of_kin"][0]["full_name"] == "Bob Kin"
    assert len(payload["beneficiaries"]) == 1
    assert payload["beneficiaries"][0]["full_name"] == "Carol Ben"

    assert len(payload["documents"]) == 1
    assert payload["documents"][0]["kind"] == "nin_card"
    assert payload["documents"][0]["download_url"] == "https://example.test/signed"


def test_export_writes_dsr_request_row(db_session, tenant):
    """D2: export writes a completed MemberDsrRequest row."""
    from app.tenants.members.models import MemberDsrRequest
    from app.tenants.members.services.dsr_service import DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    mock_store = MagicMock()
    mock_store.presign_get = MagicMock(return_value="https://example.test/signed")

    with patch(
        "app.tenants.members.services.dsr_service.get_store",
        return_value=mock_store,
    ):
        DsrService.export(mid, actor_user_id=42)

    db_session.expire_all()
    rows = db_session.query(MemberDsrRequest).filter_by(member_id=mid, request_kind="export").all()
    assert len(rows) == 1, f"expected 1 export row, got {len(rows)}"
    row = rows[0]
    assert row.status == "completed"
    assert row.requested_by_user_id == 42
    assert row.completed_at is not None


def test_export_refuses_self_approval(db_session, tenant):
    """ADR-0058 D4: approver cannot be the same as the initiator."""
    from app.tenants.members.services.dsr_service import DsrError, DsrService

    member = _make_member_with_pii(db_session, tenant)
    mid = member.id

    with pytest.raises(DsrError, match="Approver cannot be the DSR initiator"):
        DsrService.export(mid, actor_user_id=7, approver_id=7)


def test_export_unknown_member_raises(db_session, tenant):
    """D3: unknown member id raises DsrError member_not_found."""
    from app.tenants.members.services.dsr_service import DsrError, DsrService

    with pytest.raises(DsrError, match="member_not_found"):
        DsrService.export(99999999, actor_user_id=None)
