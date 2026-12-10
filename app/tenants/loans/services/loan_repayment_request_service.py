"""Member-initiated loan repayment requests with staff approval.

Mirrors savings_request_service — shape (submit/approve/reject) identical
so the API + mobile layers can be similarly structured.

Key difference: approve() calls repayment_service.post(), which:
  - Locks the loan row (SELECT ... FOR UPDATE)
  - Allocates the payment (penalty -> interest -> principal -> credit)
  - Creates a LoanTransaction row (flushed, not committed)
  - Posts GL entries
  - May flip the loan state or close it

repayment_service.post() returns the mutated Loan, NOT the txn. We
recover the resulting txn id via a post-flush query. Safe because the
loan row lock held inside post() is not released until we commit, so
no other posting for the same loan can interleave between post()
returning and our query.

Serialization: SELECT ... FOR UPDATE on the request row prevents double
approval. repayment_service.post() additionally locks the loan row, so
a teller approval + a concurrent HTML-portal posting cannot race.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db

from . import repayment_service
from .loan_service import LoanServiceError


class LoanRepaymentRequestError(Exception):
    pass


class LoanRepaymentRequestNotFound(LoanRepaymentRequestError):
    pass


class LoanRepaymentRequestNotPending(LoanRepaymentRequestError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _tenant_user_id(tenant_id: int) -> int | None:
    """First users.id for the tenant (FK target for decided_by_user_id)."""
    return db.session.execute(
        text("SELECT id FROM users WHERE tenant_id = :t ORDER BY id LIMIT 1"),
        {"t": tenant_id},
    ).scalar()


def submit_repayment(*, loan_id: int, amount, member_id: int, notes: str | None = None) -> dict:
    try:
        amt = Decimal(str(amount))
    except Exception:
        raise LoanRepaymentRequestError("invalid_amount")
    if amt <= 0:
        raise LoanRepaymentRequestError("invalid_amount")

    loan_row = db.session.execute(
        text("SELECT tenant_id, member_id, status FROM loans WHERE id = :l"),
        {"l": loan_id},
    ).fetchone()
    if loan_row is None:
        raise LoanRepaymentRequestError("loan_not_found")
    tenant_id, loan_member_id, loan_status = loan_row[0], loan_row[1], loan_row[2]
    if loan_member_id != member_id:
        raise LoanRepaymentRequestError("loan_not_owned_by_member")
    if loan_status not in ("active", "in_arrears"):
        raise LoanRepaymentRequestError(f"loan_not_repayable (status={loan_status})")

    result = db.session.execute(
        text("""
            INSERT INTO loan_repayment_requests
              (tenant_id, loan_id, member_id, amount, status, notes,
               requested_at, created_at, updated_at)
            VALUES
              (:t, :l, :m, :amt, 'pending', :n, NOW(), NOW(), NOW())
            RETURNING id, status, requested_at
        """),
        {"t": tenant_id, "l": loan_id, "m": member_id, "amt": str(amt), "n": notes},
    ).fetchone()
    db.session.commit()

    return {
        "id": result[0],
        "status": result[1],
        "amount": str(amt),
        "requested_at": result[2].isoformat() if result[2] else None,
    }


def list_member_requests(*, member_id: int, tenant_id: int, limit: int = 50) -> list[dict]:
    rows = db.session.execute(
        text("""
            SELECT id, loan_id, amount, status, requested_at, decided_at,
                   decision_notes, resulting_transaction_id
            FROM loan_repayment_requests
            WHERE tenant_id = :t AND member_id = :m
            ORDER BY requested_at DESC
            LIMIT :l
        """),
        {"t": tenant_id, "m": member_id, "l": limit},
    ).fetchall()
    return [
        {
            "id": r[0],
            "loan_id": r[1],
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
            SELECT lrr.id, lrr.amount, lrr.requested_at, lrr.notes,
                   lrr.loan_id, lrr.member_id,
                   m.member_no, m.first_name, m.last_name
            FROM loan_repayment_requests lrr
            JOIN members m ON m.id = lrr.member_id
            WHERE lrr.tenant_id = :t AND lrr.status = 'pending'
            ORDER BY lrr.requested_at ASC
            LIMIT :l
        """),
        {"t": tenant_id, "l": limit},
    ).fetchall()
    return [
        {
            "id": r[0],
            "amount": str(r[1]),
            "requested_at": r[2].isoformat() if r[2] else None,
            "notes": r[3],
            "loan_id": r[4],
            "member_id": r[5],
            "member_no": r[6],
            "member_name": f"{r[7] or ''} {r[8] or ''}".strip(),
        }
        for r in rows
    ]


def approve(
    *, request_id: int, tenant_id: int, approver_user_id: int | None, reason: str | None = None
) -> dict:
    """Approve a pending repayment request: post via repayment_service, link txn."""
    req = db.session.execute(
        text("""
            SELECT id, tenant_id, loan_id, member_id, amount, status
            FROM loan_repayment_requests
            WHERE id = :id AND tenant_id = :t
            FOR UPDATE
        """),
        {"id": request_id, "t": tenant_id},
    ).fetchone()
    if req is None:
        db.session.rollback()
        raise LoanRepaymentRequestNotFound("request_not_found")
    if req[5] != "pending":
        db.session.rollback()
        raise LoanRepaymentRequestNotPending(f"request_not_pending (status={req[5]})")

    loan_id, amount = req[2], req[4]
    decided_by = approver_user_id or _tenant_user_id(tenant_id)

    try:
        from app.tenants.loans.models import Loan

        loan = db.session.get(Loan, loan_id)
        if loan is None:
            raise LoanRepaymentRequestError("loan_not_found")

        repayment_service.post(
            loan,
            amount=amount,
            posting_date=date.today(),
            actor_id=decided_by,
        )
        # post() flushed the LoanTransaction internally. Recover its id.
        # Safe: loan row lock still held (no commit yet), so nothing else
        # can have inserted a newer txn for this loan.
        txn_id = db.session.execute(
            text("SELECT id FROM loan_transactions WHERE loan_id = :l ORDER BY id DESC LIMIT 1"),
            {"l": loan_id},
        ).scalar()
        if txn_id is None:
            raise LoanRepaymentRequestError("txn_missing_after_post")

        db.session.execute(
            text("""
                UPDATE loan_repayment_requests
                SET status = 'approved',
                    decided_by_user_id = :u,
                    decided_at = NOW(),
                    decision_notes = :r,
                    resulting_transaction_id = :txn,
                    updated_at = NOW()
                WHERE id = :id
            """),
            {"u": decided_by, "r": reason, "txn": txn_id, "id": request_id},
        )
        db.session.commit()
        return {
            "ok": True,
            "request_id": request_id,
            "status": "approved",
            "transaction_id": txn_id,
        }
    except LoanServiceError as e:
        db.session.rollback()
        raise LoanRepaymentRequestError(f"repayment_failed: {e}")
    except Exception as e:
        db.session.rollback()
        raise LoanRepaymentRequestError(f"approval_failed: {e}")


def reject(*, request_id: int, tenant_id: int, approver_user_id: int | None, reason: str) -> dict:
    req = db.session.execute(
        text(
            "SELECT id, status FROM loan_repayment_requests WHERE id = :id AND tenant_id = :t FOR UPDATE"
        ),
        {"id": request_id, "t": tenant_id},
    ).fetchone()
    if req is None:
        db.session.rollback()
        raise LoanRepaymentRequestNotFound("request_not_found")
    if req[1] != "pending":
        db.session.rollback()
        raise LoanRepaymentRequestNotPending(f"request_not_pending (status={req[1]})")

    decided_by = approver_user_id or _tenant_user_id(tenant_id)
    db.session.execute(
        text("""
            UPDATE loan_repayment_requests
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
