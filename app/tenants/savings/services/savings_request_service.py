"""Member-initiated savings requests (deposit/withdraw) with staff approval.

Teller-initiated transactions bypass this queue and use transaction_service
directly for immediate posting. Only portal/mobile requests go through here.

Flow:
    submit_*  ->  status=pending   (no balance change, no ledger entry)
    approve   ->  calls transaction_service.{deposit,withdraw}(), links txn,
                  status=approved, decision recorded
    reject    ->  status=rejected, decision recorded

All approve/reject operations are serialized with SELECT ... FOR UPDATE on the
request row to prevent double-approval races.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db

from . import transaction_service
from .transaction_service import TransactionError


class SavingsRequestError(Exception):
    pass


class SavingsRequestNotFound(SavingsRequestError):
    pass


class SavingsRequestNotPending(SavingsRequestError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _tenant_user_id(tenant_id: int) -> int | None:
    """First users.id for the tenant (FK target for decided_by_user_id)."""
    return db.session.execute(
        text("SELECT id FROM users WHERE tenant_id = :t ORDER BY id LIMIT 1"),
        {"t": tenant_id},
    ).scalar()


def submit_deposit(*, account_id: int, amount, member_id: int, notes: str | None = None) -> dict:
    return _submit(
        "deposit", account_id=account_id, amount=amount, member_id=member_id, notes=notes
    )


def submit_withdrawal(*, account_id: int, amount, member_id: int, notes: str | None = None) -> dict:
    # Guard: reject at submit time if balance is clearly insufficient.
    # Approval re-checks under lock (balance may have moved).
    row = db.session.execute(
        text("SELECT tenant_id, balance FROM savings_accounts WHERE id = :a"),
        {"a": account_id},
    ).fetchone()
    if row is None:
        raise SavingsRequestError("account_not_found")
    if Decimal(str(row[1])) < Decimal(str(amount)):
        raise SavingsRequestError("insufficient_funds")
    return _submit(
        "withdrawal", account_id=account_id, amount=amount, member_id=member_id, notes=notes
    )


def _submit(kind: str, *, account_id: int, amount, member_id: int, notes: str | None) -> dict:
    try:
        amt = Decimal(str(amount))
    except Exception:
        raise SavingsRequestError("invalid_amount")
    if amt <= 0:
        raise SavingsRequestError("invalid_amount")

    acct = db.session.execute(
        text("SELECT tenant_id FROM savings_accounts WHERE id = :a"),
        {"a": account_id},
    ).fetchone()
    if acct is None:
        raise SavingsRequestError("account_not_found")
    tenant_id = acct[0]

    result = db.session.execute(
        text("""
            INSERT INTO savings_requests
              (tenant_id, account_id, member_id, kind, amount, status, notes, requested_at, created_at, updated_at)
            VALUES
              (:t, :a, :m, :k, :amt, 'pending', :n, NOW(), NOW(), NOW())
            RETURNING id, status, requested_at
        """),
        {"t": tenant_id, "a": account_id, "m": member_id, "k": kind, "amt": str(amt), "n": notes},
    ).fetchone()
    db.session.commit()

    return {
        "id": result[0],
        "status": result[1],
        "kind": kind,
        "amount": str(amt),
        "requested_at": result[2].isoformat() if result[2] else None,
    }


def list_member_requests(*, member_id: int, tenant_id: int, limit: int = 50) -> list[dict]:
    rows = db.session.execute(
        text("""
            SELECT id, kind, amount, status, requested_at, decided_at, decision_notes, resulting_transaction_id
            FROM savings_requests
            WHERE tenant_id = :t AND member_id = :m
            ORDER BY requested_at DESC
            LIMIT :l
        """),
        {"t": tenant_id, "m": member_id, "l": limit},
    ).fetchall()
    return [
        {
            "id": r[0],
            "kind": r[1],
            "amount": str(r[2]),
            "status": r[3],
            "requested_at": r[4].isoformat() if r[4] else None,
            "decided_at": r[5].isoformat() if r[5] else None,
            "decision_notes": r[6],
            "resulting_transaction_id": r[7],
        }
        for r in rows
    ]


def list_pending(*, tenant_id: int, limit: int = 100) -> list[dict]:
    rows = db.session.execute(
        text("""
            SELECT sr.id, sr.kind, sr.amount, sr.requested_at, sr.notes,
                   sr.account_id, sr.member_id,
                   m.member_no, m.first_name, m.last_name
            FROM savings_requests sr
            JOIN members m ON m.id = sr.member_id
            WHERE sr.tenant_id = :t AND sr.status = 'pending'
            ORDER BY sr.requested_at ASC
            LIMIT :l
        """),
        {"t": tenant_id, "l": limit},
    ).fetchall()
    return [
        {
            "id": r[0],
            "kind": r[1],
            "amount": str(r[2]),
            "requested_at": r[3].isoformat() if r[3] else None,
            "notes": r[4],
            "account_id": r[5],
            "member_id": r[6],
            "member_no": r[7],
            "member_name": f"{r[8] or ''} {r[9] or ''}".strip(),
        }
        for r in rows
    ]


def approve(
    *, request_id: int, tenant_id: int, approver_user_id: int | None, reason: str | None = None
) -> dict:
    """Approve a pending request: calls transaction_service, links resulting txn.

    Serialization: SELECT ... FOR UPDATE on the request row prevents double approval.
    """
    req = db.session.execute(
        text("""
            SELECT id, tenant_id, account_id, member_id, kind, amount, status
            FROM savings_requests
            WHERE id = :id AND tenant_id = :t
            FOR UPDATE
        """),
        {"id": request_id, "t": tenant_id},
    ).fetchone()
    if req is None:
        db.session.rollback()
        raise SavingsRequestNotFound("request_not_found")
    if req[6] != "pending":
        db.session.rollback()
        raise SavingsRequestNotPending(f"request_not_pending (status={req[6]})")

    kind, amount, account_id = req[4], req[5], req[2]

    # Approver user id: explicit or fall back to any user in tenant
    decided_by = approver_user_id or _tenant_user_id(tenant_id)

    try:
        if kind == "deposit":
            txn = transaction_service.deposit(
                account_id=account_id,
                amount=amount,
                actor_id=decided_by,
            )
        elif kind == "withdrawal":
            txn = transaction_service.withdraw(
                account_id=account_id,
                amount=amount,
                actor_id=decided_by,
                approver_id=decided_by,
                approval_reason=reason or "portal_request_approved",
            )
        else:
            raise SavingsRequestError(f"unknown_kind:{kind}")

        db.session.execute(
            text("""
                UPDATE savings_requests
                SET status = 'approved',
                    decided_by_user_id = :u,
                    decided_at = NOW(),
                    decision_notes = :r,
                    resulting_transaction_id = :txn,
                    updated_at = NOW()
                WHERE id = :id
            """),
            {"u": decided_by, "r": reason, "txn": txn.id, "id": request_id},
        )
        db.session.commit()
        return {
            "ok": True,
            "request_id": request_id,
            "status": "approved",
            "transaction_id": txn.id,
        }
    except TransactionError as e:
        db.session.rollback()
        raise SavingsRequestError(f"transaction_failed: {e}")
    except Exception as e:
        db.session.rollback()
        raise SavingsRequestError(f"approval_failed: {e}")


def reject(*, request_id: int, tenant_id: int, approver_user_id: int | None, reason: str) -> dict:
    req = db.session.execute(
        text(
            "SELECT id, status FROM savings_requests WHERE id = :id AND tenant_id = :t FOR UPDATE"
        ),
        {"id": request_id, "t": tenant_id},
    ).fetchone()
    if req is None:
        db.session.rollback()
        raise SavingsRequestNotFound("request_not_found")
    if req[1] != "pending":
        db.session.rollback()
        raise SavingsRequestNotPending(f"request_not_pending (status={req[1]})")

    decided_by = approver_user_id or _tenant_user_id(tenant_id)
    db.session.execute(
        text("""
            UPDATE savings_requests
            SET status = 'rejected',
                decided_by_user_id = :u,
                decided_at = NOW(),
                decision_notes = :r,
                updated_at = NOW()
            WHERE id = :id
        """),
        {"u": decided_by, "r": reason, "id": request_id},
    )
    db.session.commit()
    return {"ok": True, "request_id": request_id, "status": "rejected"}
