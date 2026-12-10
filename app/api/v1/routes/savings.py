"""Savings endpoints for /api/v1 (Phase 8.3 commit 7, ADR-0050 section 4.1).

Endpoints (README section Endpoints L429):
    GET  /api/v1/savings/accounts     list accounts (paginated, filters)
    POST /api/v1/savings/deposits     deposit money (idempotent)
    POST /api/v1/savings/withdrawals  withdraw money (idempotent,
                                       maker-checker above threshold)

Money movements are the strictest endpoints in the API: they must be
idempotent, they must roll back cleanly on error, and above-threshold
withdrawals must collect an approver credential in the same request.

Amount handling: request amount is Decimal-parsed and finite/positive
validated before hitting the service. transaction_service._validate_amount
then quantizes to 2dp (ROUND_HALF_UP). Responses serialize Decimal fields
as strings to avoid JSON float precision loss.

Maker-checker per ADR-0025:
    - Threshold read from TenantConfig.settings['maker_checker_threshold'],
      defaulting to maker_checker_service.DEFAULT_THRESHOLD.
    - Above-threshold withdrawals require approver_username and
      approver_password in the request body. The approver must be a
      different user holding savings.approve; maker_checker_service
      enforces both checks. Below-threshold withdrawals and all deposits
      skip the approval path.
    - Four MakerCheckerError codes surface as 422: approval_required,
      approval_invalid_credentials, self_approval_refused,
      approver_lacks_permission.

override_minimum is NOT exposed in v1 -- it bypasses the product minimum-
balance floor. The web UI gates it behind savings.approve. A future
endpoint may expose it with an explicit approver flow; out of scope here.
"""

from decimal import Decimal, InvalidOperation

from flask import jsonify, request
from flask_jwt_extended import current_user, jwt_required

from ....extensions import db
from ....tenants.savings.models import ACCOUNT_STATUSES, SavingsAccount
from ....tenants.savings.services import (
    account_service,
    maker_checker_service,
    transaction_service,
)
from ....tenants.savings.services.account_service import AccountNotFound
from ....tenants.savings.services.maker_checker_service import MakerCheckerError
from ....tenants.savings.services.transaction_service import TransactionError
from ..blueprint import bp
from ..errors import api_error
from ..middleware import api_require_permission, idempotent, paginate

# ===========================================================================
# Serialization
# ===========================================================================


def _account_to_dict(acct: SavingsAccount) -> dict:
    return {
        "id": acct.id,
        "account_no": acct.account_no,
        "member_id": acct.member_id,
        "product_id": acct.product_id,
        "balance": str(acct.balance),
        "status": acct.status,
        "opened_at": acct.opened_at.isoformat() if acct.opened_at else None,
        "closed_at": acct.closed_at.isoformat() if acct.closed_at else None,
    }


def _txn_to_dict(txn) -> dict:
    return {
        "id": txn.id,
        "account_id": txn.account_id,
        "kind": txn.kind,
        "amount": str(txn.amount),
        "balance_after": str(txn.balance_after),
        "posted_at": txn.posted_at.isoformat() if txn.posted_at else None,
        "posted_by_user_id": txn.posted_by_user_id,
        "approved_by_user_id": txn.approved_by_user_id,
        "approval_reason": txn.approval_reason,
        "notes": txn.notes,
    }


# ===========================================================================
# Error mapping
# ===========================================================================


def _transaction_error_response(exc: TransactionError):
    msg = str(exc)
    if "insufficient_funds" in msg:
        return api_error(
            422, code="insufficient_funds", message="Insufficient balance for this withdrawal."
        )
    if "amount must be" in msg:
        return api_error(422, code="invalid_amount", message=msg)
    if "minimum of" in msg:
        return api_error(422, code="below_minimum_balance", message=msg)
    if "cannot deposit" in msg or "cannot withdraw" in msg:
        return api_error(422, code="account_not_active", message=msg)
    if "not found" in msg:
        return api_error(404, code="not_found", message=msg)
    return api_error(422, code="transaction_failed", message=msg)


_APPROVAL_MESSAGES = {
    "approval_required": (
        "Withdrawal exceeds the approval threshold. Supply "
        "approver_username and approver_password."
    ),
    "approval_invalid_credentials": "Approver credentials are incorrect.",
    "self_approval_refused": ("The approver cannot be the person who initiated the withdrawal."),
    "approver_lacks_permission": "The approver lacks savings.approve.",
}


def _maker_checker_error_response(exc: MakerCheckerError):
    return api_error(
        422,
        code=exc.code,
        message=_APPROVAL_MESSAGES.get(exc.code, str(exc) or exc.code),
    )


# ===========================================================================
# Request validation
# ===========================================================================


def _parse_account_id(body):
    raw = body.get("account_id")
    if raw is None:
        return None, api_error(422, code="missing_account_id", message="account_id is required.")
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, api_error(
            422, code="invalid_account_id", message="account_id must be an integer."
        )


def _parse_amount(body):
    raw = body.get("amount")
    if raw is None:
        return None, api_error(422, code="missing_amount", message="amount is required.")
    try:
        amount = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None, api_error(422, code="invalid_amount", message="amount must be numeric.")
    if not amount.is_finite() or amount <= 0:
        return None, api_error(
            422, code="invalid_amount", message="amount must be a positive finite number."
        )
    return amount, None


# ===========================================================================
# Endpoints
# ===========================================================================


@bp.route("/savings/accounts", methods=["GET"])
@jwt_required()
@api_require_permission("savings.read")
def list_accounts():
    member_id = request.args.get("member_id", type=int)
    product_id = request.args.get("product_id", type=int)
    status = request.args.get("status") or None

    if status is not None and status not in ACCOUNT_STATUSES:
        return api_error(
            400,
            code="invalid_status",
            message=f"Unknown status {status!r}. Valid: {', '.join(ACCOUNT_STATUSES)}.",
        )

    q = SavingsAccount.query
    if member_id is not None:
        q = q.filter(SavingsAccount.member_id == member_id)
    if product_id is not None:
        q = q.filter(SavingsAccount.product_id == product_id)
    if status is not None:
        q = q.filter(SavingsAccount.status == status)
    q = q.order_by(SavingsAccount.account_no.asc())

    envelope = paginate(q)
    envelope["items"] = [_account_to_dict(a) for a in envelope["items"]]
    return jsonify(envelope), 200


@bp.route("/savings/deposits", methods=["POST"])
@jwt_required()
@api_require_permission("savings.transact")
@idempotent()
def create_deposit():
    body = request.get_json(silent=True) or {}
    account_id, err = _parse_account_id(body)
    if err:
        return err
    amount, err = _parse_amount(body)
    if err:
        return err

    try:
        account_service.get_account(account_id)
    except AccountNotFound:
        return api_error(404, code="not_found", message="Savings account not found.")

    try:
        txn = transaction_service.deposit(
            account_id=account_id,
            amount=amount,
            actor_id=getattr(current_user, "id", None),
            notes=body.get("notes"),
        )
    except TransactionError as exc:
        # transaction_service._lock_account issued SELECT ... FOR UPDATE
        # before raising. Without a rollback the row lock survives until
        # the session is garbage-collected, blocking concurrent writes
        # and cleanup DELETEs. Release it now.
        db.session.rollback()
        return _transaction_error_response(exc)

    # transaction_service.deposit does not commit -- it relies on the
    # caller (the web route via Flask-SQLAlchemy teardown, or us here).
    # Without an explicit commit the deposit is rolled back at request
    # teardown AND the SELECT ... FOR UPDATE row lock from _lock_account
    # is never released, blocking later writes and cleanup. Commit here
    # so the money movement is durable before we return.
    db.session.commit()
    return jsonify({"item": _txn_to_dict(txn)}), 201


@bp.route("/savings/withdrawals", methods=["POST"])
@jwt_required()
@api_require_permission("savings.transact")
@idempotent()
def create_withdrawal():
    body = request.get_json(silent=True) or {}
    account_id, err = _parse_account_id(body)
    if err:
        return err
    amount, err = _parse_amount(body)
    if err:
        return err

    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        return api_error(404, code="not_found", message="Savings account not found.")

    try:
        approver_id = maker_checker_service.require_approval(
            tenant_id=int(account.tenant_id),
            amount=amount,
            maker_user_id=getattr(current_user, "id", None),
            approver_username=body.get("approver_username"),
            approver_password=body.get("approver_password"),
        )
    except MakerCheckerError as exc:
        return _maker_checker_error_response(exc)

    try:
        txn = transaction_service.withdraw(
            account_id=account_id,
            amount=amount,
            actor_id=getattr(current_user, "id", None),
            approver_id=approver_id,
            approval_reason=body.get("approval_reason"),
            notes=body.get("notes"),
        )
    except TransactionError as exc:
        # Same rationale as create_deposit: release the FOR UPDATE lock
        # before returning, so teardown and concurrent writes do not
        # block waiting for a lock on a row this request will not modify.
        db.session.rollback()
        return _transaction_error_response(exc)

    # Same rationale as create_deposit.
    db.session.commit()
    return jsonify({"item": _txn_to_dict(txn)}), 201
