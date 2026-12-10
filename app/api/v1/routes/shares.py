"""Shares endpoints for /api/v1 (Phase 8.3 commit 8, ADR-0050 section 4.1).

Endpoints (README section Endpoints L431):
    GET  /api/v1/shares/accounts     list accounts (paginated, filters)
    POST /api/v1/shares/purchases    buy shares (idempotent)

Reuses shares.services.transaction_service.purchase and
account_service.get_account. RLS plus TenantMixin auto-filtering; no
manual tenant filter.

Amount is computed by the service (par_value x shares) and returned in
the transaction. Route serializes Decimal as string.

Service contract: services never commit -- the caller owns the boundary
(explicitly stated in shares/services/__init__.py docstring). This route
therefore commits after success and rolls back on SharesError
specifically because _lock_account issues SELECT ... FOR UPDATE and a
raised error after the lock is taken would leave the row locked until
session cleanup.

Purchase is not subject to maker-checker (ADR-0026 section D7 -- only
redemptions below the product minimum require override). Only
POST /shares/purchases is in scope; redeem and transfer endpoints are
not in README L431 and land in a later phase.
"""

from flask import jsonify, request
from flask_jwt_extended import current_user, jwt_required

from ....extensions import db
from ....tenants.shares.models import ShareAccount
from ....tenants.shares.services import account_service, transaction_service
from ....tenants.shares.services.account_service import AccountNotFound
from ....tenants.shares.services.transaction_service import SharesError
from ..blueprint import bp
from ..errors import api_error
from ..middleware import api_require_permission, idempotent, paginate

# ===========================================================================
# Serialization
# ===========================================================================


def _account_to_dict(acct: ShareAccount) -> dict:
    return {
        "id": acct.id,
        "member_id": acct.member_id,
        "product_id": acct.product_id,
        "shares_held": acct.shares_held,
        "opened_at": acct.opened_at.isoformat() if acct.opened_at else None,
    }


def _txn_to_dict(txn) -> dict:
    posted = getattr(txn, "posted_at", None)
    return {
        "id": txn.id,
        "account_id": txn.account_id,
        "kind": txn.kind,
        "shares": txn.shares,
        "amount": str(txn.amount),
        "posted_at": posted.isoformat() if posted else None,
        "posted_by_user_id": txn.posted_by_user_id,
        "notes": txn.notes,
        "overridden_by_user_id": getattr(txn, "overridden_by_user_id", None),
        "override_reason": getattr(txn, "override_reason", None),
    }


# ===========================================================================
# Error mapping
# ===========================================================================


def _shares_error_response(exc: SharesError):
    code = getattr(exc, "code", None) or "shares_error"
    msg = str(exc) or code
    if "not found" in msg or code == "account_not_found":
        return api_error(404, code="not_found", message=msg)
    return api_error(422, code=code, message=msg)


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


def _parse_shares(body):
    raw = body.get("shares")
    if raw is None:
        return None, api_error(422, code="missing_shares", message="shares is required.")
    try:
        shares = int(raw)
    except (TypeError, ValueError):
        return None, api_error(422, code="invalid_shares", message="shares must be an integer.")
    if shares <= 0:
        return None, api_error(422, code="invalid_shares", message="shares must be positive.")
    return shares, None


# ===========================================================================
# Endpoints
# ===========================================================================


@bp.route("/shares/accounts", methods=["GET"])
@jwt_required()
@api_require_permission("shares.read")
def list_share_accounts():
    member_id = request.args.get("member_id", type=int)
    product_id = request.args.get("product_id", type=int)

    q = ShareAccount.query
    if member_id is not None:
        q = q.filter(ShareAccount.member_id == member_id)
    if product_id is not None:
        q = q.filter(ShareAccount.product_id == product_id)
    q = q.order_by(ShareAccount.id.asc())

    envelope = paginate(q)
    envelope["items"] = [_account_to_dict(a) for a in envelope["items"]]
    return jsonify(envelope), 200


@bp.route("/shares/purchases", methods=["POST"])
@jwt_required()
@api_require_permission("shares.transact")
@idempotent()
def create_share_purchase():
    body = request.get_json(silent=True) or {}
    account_id, err = _parse_account_id(body)
    if err:
        return err
    shares, err = _parse_shares(body)
    if err:
        return err

    try:
        account_service.get_account(account_id)
    except AccountNotFound:
        return api_error(404, code="not_found", message="Share account not found.")

    try:
        txn = transaction_service.purchase(
            account_id=account_id,
            shares=shares,
            actor_id=getattr(current_user, "id", None),
            notes=body.get("notes"),
        )
    except SharesError as exc:
        # Release the FOR UPDATE lock from _lock_account before returning.
        # Without a rollback the row lock survives until session cleanup,
        # blocking concurrent writes and teardown DELETEs.
        db.session.rollback()
        return _shares_error_response(exc)

    # services/__init__.py: services flush() but do not commit -- caller
    # owns the boundary. Commit here so the purchase is durable before we
    # return; without it, the write is rolled back at request teardown.
    db.session.commit()
    return jsonify({"item": _txn_to_dict(txn)}), 201
