"""Data Subject Rights service (ADR-0051, Phase 9.2a).

Implements the DPA 2019 access and erasure rights. Correction is the
existing member edit route (ADR-0051 D1).

- erase:      ADR-0051 D4-D11 -- pseudonymize PII, seal in escrow.
- read_escrow: ADR-0051 D6 -- decrypt sealed PII with a required reason.
- export:     deferred to next commit; see ADR-0051 R5.

Escrow encryption uses the app-wide ``app.enc_key`` passphrase (R3).
Per-tenant isolation is enforced by RLS + tenant_id, not by key
separation -- the same posture as ``members.nin_enc`` today.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, inspect, text

from app.core.security.crypto import decrypt_sql
from app.core.storage import get_store
from app.extensions import db
from app.tenants.members.models import (
    Member,
    MemberDsrRequest,
    MemberPiiEscrow,
)

# S.I. 51/2020 Reg 33(1) requires 10 years after account closure.
# 10 * 365 + 3 leap days covers any 10-year span. The CHECK on
# member_pii_escrow enforces >= sealed_at + 10 years.
_RETENTION_DAYS = 3653


class DsrError(Exception):
    """Domain error for DSR operations."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class DsrService:
    @classmethod
    def erase(
        cls,
        member_id: int,
        actor_user_id: int | None,
        reason: str,
        approver_id: int | None = None,
    ) -> MemberDsrRequest:
        """Pseudonymize a member's PII and seal it in escrow (D4-D11)."""
        # ADR-0058 D4: distinct second-actor sign-off of DSR critical path.
        # Defense-in-depth self-approval check; route layer enforces the
        # real approver requirement. CLI/direct callers may pass None
        # (bulk path); route always passes a distinct approver id.
        if (
            approver_id is not None
            and actor_user_id is not None
            and int(approver_id) == int(actor_user_id)
        ):
            raise DsrError(
                "self_approval_refused",
                "Approver cannot be the DSR initiator.",
            )
        if not reason or not reason.strip():
            raise DsrError("reason_required", "A written reason is required.")

        member = db.session.get(Member, member_id)
        if member is None:
            raise DsrError("member_not_found")

        existing = db.session.query(MemberPiiEscrow).filter_by(original_member_id=member_id).first()
        if existing is not None:
            raise DsrError("already_erased")

        # 1. Snapshot PII BEFORE mutation (D5).
        snapshot = _snapshot_pii(member)

        # 2. Apply the erasure policy FIRST (nulls photo_doc_id /
        #    signature_doc_id among everything else). Then flush so
        #    those FKs are NULL before we DELETE the documents.
        _apply_erasure_policy(member)
        db.session.flush()

        # 3. Cascade-delete documents (FKs already NULL). Capture S3
        #    keys for post-commit best-effort delete (D9).
        s3_keys = _delete_documents(member)

        # 4. Cascade-delete next_of_kin + beneficiaries (D9).
        member.next_of_kin.clear()
        member.beneficiaries.clear()

        # 5. Seal escrow row (D5).
        sealed_at = datetime.now(UTC)
        escrow = MemberPiiEscrow(
            original_member_id=member_id,
            sealed_at=sealed_at,
            retain_until=sealed_at.date() + timedelta(days=_RETENTION_DAYS),
            pii_blob=func.pgp_sym_encrypt(
                json.dumps(snapshot),
                text("current_setting('app.enc_key')"),
            ),
        )
        db.session.add(escrow)
        db.session.flush()  # populate escrow.id

        # 6. Log the DSR request (D2).
        dsr = MemberDsrRequest(
            member_id=member_id,
            request_kind="erase",
            status="completed",
            requested_at=sealed_at,
            requested_by_user_id=actor_user_id,
            approved_by_user_id=approver_id,
            reason=reason,
            completed_at=sealed_at,
            escrow_id=escrow.id,
        )
        db.session.add(dsr)

        # 6b. Queue data.dsr_erasure for post-commit rule eval.
        #     try/except: an anomaly-system regression must never block
        #     the erasure transaction (ADR-0052 R8 discipline).
        try:
            from app.core.anomaly import queue_anomaly_event

            queue_anomaly_event(
                "data.dsr_erasure",
                {
                    "user_id": actor_user_id,
                    "member_id": member.id,
                },
            )
        except Exception:
            pass

        # 7. Single commit: member UPDATE + escrow INSERT + DSR INSERT
        #    + cascade DELETEs all land atomically.
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        # 8. Best-effort S3 delete AFTER commit (D9). A failure here
        #    leaves orphaned objects; the escrow preserves the PII
        #    content that the deleted document carried.
        _best_effort_s3_delete(s3_keys)

        return dsr

    @classmethod
    def read_escrow(
        cls,
        escrow_id: int,
        actor_user_id: int,
        reason: str,
    ) -> dict:
        """Read sealed PII, recording the access in access_log (D6)."""
        if not reason or not reason.strip():
            raise DsrError("reason_required", "A written reason is required.")

        escrow = db.session.get(MemberPiiEscrow, escrow_id)
        if escrow is None:
            # RLS hides cross-tenant rows too -- same error code either way.
            raise DsrError("escrow_not_found")

        # Append access_log entry BEFORE decryption (D6: log the
        # attempt, not only the success).
        entry = {
            "accessed_at": datetime.now(UTC).isoformat(),
            "accessed_by_user_id": actor_user_id,
            "reason": reason,
        }
        escrow.access_log = [*list(escrow.access_log or []), entry]

        # Decrypt the blob. The DB RLS policy is the second gate.
        decrypted = (
            db.session.query(decrypt_sql(MemberPiiEscrow.pii_blob))
            .filter(MemberPiiEscrow.id == escrow_id)
            .scalar()
        )

        try:
            from app.core.anomaly import queue_anomaly_event

            queue_anomaly_event(
                "data.escrow_read",
                {
                    "user_id": actor_user_id,
                    "escrow_id": escrow_id,
                },
            )
        except Exception:
            pass
        db.session.commit()

        if decrypted is None:
            raise DsrError("escrow_decrypt_failed")

        return json.loads(decrypted)

    @classmethod
    def export(
        cls,
        member_id: int,
        actor_user_id: int,
        approver_id: int | None = None,
    ) -> dict:
        """Build the DPA 2019 access payload (D3)."""
        # ADR-0058 D4: distinct second-actor sign-off of DSR critical path.
        if approver_id is not None and int(approver_id) == int(actor_user_id):
            raise DsrError(
                "self_approval_refused",
                "Approver cannot be the DSR initiator.",
            )
        member = db.session.get(Member, member_id)
        if member is None:
            raise DsrError("member_not_found")

        exported_at = datetime.now(UTC)

        payload = {
            "exported_at": exported_at.isoformat(),
            "member": _serialize_member(member),
            "next_of_kin": [_row_to_dict(k) for k in list(member.next_of_kin)],
            "beneficiaries": [_row_to_dict(b) for b in list(member.beneficiaries)],
            "documents": _serialize_documents(member),
        }
        for section_name, module_path, class_name in _FINANCIAL_SECTIONS:
            payload[section_name] = _export_financial_section(module_path, class_name, member_id)

        dsr = MemberDsrRequest(
            member_id=member_id,
            request_kind="export",
            status="completed",
            requested_at=exported_at,
            requested_by_user_id=actor_user_id,
            approved_by_user_id=approver_id,
            completed_at=exported_at,
        )
        db.session.add(dsr)
        db.session.commit()

        return payload


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _snapshot_pii(member: Member) -> dict:
    """Build the PII snapshot per ADR-0051 D5.

    Encrypted byte columns (``nin_enc``, ``phone_enc``) are base64-encoded
    before inclusion so the JSON is serializable. The escrow blob itself
    is then pgp_sym_encrypt'd; the base64 strings are ciphertext captured
    at erasure time. Reading the escrow requires two decrypt steps:
    pgp_sym_decrypt the blob, then pgp_sym_decrypt each base64 field
    against ``members.nin_enc`` / ``members.phone_enc``.
    """
    return {
        "first_name": member.first_name,
        "middle_name": member.middle_name,
        "last_name": member.last_name,
        "nin_enc_b64": _b64(member.nin_enc),
        "nin_hash": member.nin_hash,
        "phone_enc_b64": _b64(member.phone_enc),
        "phone_hash": member.phone_hash,
        "email": member.email,
        "address": member.address,
        "date_of_birth": (member.date_of_birth.isoformat() if member.date_of_birth else None),
        "gender": member.gender,
        "nira_verified_at": (
            member.nira_verified_at.isoformat() if member.nira_verified_at else None
        ),
        "nira_verified_name": member.nira_verified_name,
        "nira_verification_status": member.nira_verification_status,
        "nira_verification_reason": member.nira_verification_reason,
        "next_of_kin": [
            {
                "full_name": kin.full_name,
                "relationship": kin.relationship,
                "phone_enc_b64": _b64(kin.phone_enc),
                "phone_hash": kin.phone_hash,
                "address": kin.address,
                "is_primary": kin.is_primary,
            }
            for kin in list(member.next_of_kin)
        ],
        "beneficiaries": [
            {
                "full_name": ben.full_name,
                "relationship": ben.relationship,
                "phone_enc_b64": _b64(ben.phone_enc),
                "phone_hash": ben.phone_hash,
                "share_percent": str(ben.share_percent),
            }
            for ben in list(member.beneficiaries)
        ],
    }


def _apply_erasure_policy(member: Member) -> None:
    """Apply the D8 field-level erasure policy to the member row."""
    member.first_name = "Former"
    member.middle_name = None
    member.last_name = "Member"
    member.nin_enc = None
    member.nin_hash = None
    member.phone_enc = None
    member.phone_hash = None
    member.email = None
    member.address = None
    member.date_of_birth = None
    member.gender = None
    member.photo_doc_id = None
    member.signature_doc_id = None
    member.nira_verified_at = None
    member.nira_verified_name = None
    member.nira_verification_status = None
    member.nira_verification_reason = None
    member.status = "exited"
    member.status_reason = "dsr_erasure"
    # Preserved per D8: member_no, legacy_member_no, joined_at,
    # tenant_id, id, branch_id.


def _delete_documents(member: Member) -> list[str]:
    """Hard-delete member_documents rows; return S3 keys for later delete.

    Caller is expected to have nulled ``photo_doc_id`` and
    ``signature_doc_id`` (via ``_apply_erasure_policy``) and flushed,
    so the cascade DELETE does not violate the FK.
    """
    s3_keys = [doc.s3_key for doc in list(member.documents) if doc.s3_key]
    member.documents.clear()  # cascade="all, delete-orphan" -> DELETE rows
    return s3_keys


def _best_effort_s3_delete(keys: list[str]) -> None:
    """Best-effort S3 delete (D9: failures are tolerated)."""
    if not keys:
        return
    try:
        store = get_store()
    except Exception:
        return
    for key in keys:
        try:
            store.delete(key)
        except Exception:
            pass


def _b64(value: bytes | None) -> str | None:
    if value is None:
        return None
    return base64.b64encode(bytes(value)).decode("ascii")


# ---------------------------------------------------------------------------
# D3 export helpers
# ---------------------------------------------------------------------------


_FINANCIAL_SECTIONS = [
    ("savings_accounts", "app.tenants.savings.models", "SavingsAccount"),
    ("savings_transactions", "app.tenants.savings.models", "SavingsTransaction"),
    ("share_accounts", "app.tenants.shares.models", "ShareAccount"),
    ("share_transactions", "app.tenants.shares.models", "ShareTransaction"),
    ("loan_applications", "app.tenants.loans.models", "LoanApplication"),
    ("loan_transactions", "app.tenants.loans.models", "LoanTransaction"),
    ("loan_guarantors", "app.tenants.loans.models", "LoanGuarantor"),
]


def _serialize_member(member: Member) -> dict:
    """PII-safe serialization for the export envelope (D3)."""
    return {
        "member_no": member.member_no,
        "legacy_member_no": member.legacy_member_no,
        "first_name": member.first_name,
        "middle_name": member.middle_name,
        "last_name": member.last_name,
        "nin_enc_b64": _b64(member.nin_enc),
        "nin_hash": member.nin_hash,
        "phone_enc_b64": _b64(member.phone_enc),
        "phone_hash": member.phone_hash,
        "email": member.email,
        "address": member.address,
        "date_of_birth": (member.date_of_birth.isoformat() if member.date_of_birth else None),
        "gender": member.gender,
        "branch_id": member.branch_id,
        "status": member.status,
        "status_reason": member.status_reason,
        "joined_at": (member.joined_at.isoformat() if member.joined_at else None),
        "nira_verified_at": (
            member.nira_verified_at.isoformat() if member.nira_verified_at else None
        ),
        "nira_verified_name": member.nira_verified_name,
        "nira_verification_status": member.nira_verification_status,
        "created_at": (member.created_at.isoformat() if member.created_at else None),
        "updated_at": (member.updated_at.isoformat() if member.updated_at else None),
    }


def _row_to_dict(row) -> dict:
    """Generic row serialization - column names, JSON-safe values."""
    insp = inspect(row)
    out = {}
    for col in insp.mapper.column_attrs:
        v = getattr(row, col.key)
        if hasattr(v, "isoformat"):
            out[col.key] = v.isoformat()
        elif isinstance(v, bytes | bytearray):
            out[col.key] = _b64(v)
        elif isinstance(v, int | float | bool | type(None)):
            out[col.key] = v
        else:
            out[col.key] = str(v)
    return out


def _serialize_documents(member: Member) -> list[dict]:
    """Presigned URLs (5-minute TTL) for non-deleted documents (D3)."""
    try:
        store = get_store()
    except Exception:
        return []
    out = []
    for doc in list(member.documents):
        if doc.deleted_at is not None:
            continue
        try:
            url = store.presign_get(doc.s3_key, 300)
        except Exception:
            url = None
        out.append(
            {
                "kind": doc.kind,
                "uploaded_at": (doc.created_at.isoformat() if doc.created_at else None),
                "download_url": url,
            }
        )
    return out


def _export_financial_section(module_path: str, class_name: str, member_id: int) -> list[dict]:
    """Query a financial table by member FK, or [] if no FK exists.

    Per ADR-0051 D3 the financial tables hold FKs to member.id. If a
    section's model exposes neither member_id nor guarantor_member_id,
    the section returns empty - the ADR sign-off test asserts the
    expected tables DO have the FK, so a missing FK is a test failure,
    not a silent export gap.
    """
    import importlib

    try:
        mod = importlib.import_module(module_path)
        cls = getattr(mod, class_name)
    except (ImportError, AttributeError):
        return []
    insp = inspect(cls)
    for fk_name in ("member_id", "guarantor_member_id"):
        if fk_name in insp.columns:
            try:
                rows = db.session.query(cls).filter(getattr(cls, fk_name) == member_id).all()
            except Exception:
                return []
            return [_row_to_dict(r) for r in rows]
    return []
