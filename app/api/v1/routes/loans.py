"""Loan endpoints for /api/v1 (Phase 8.3 commit 11, ADR-0050 section 4.1).

Endpoints (README section Endpoints L433):
    GET  /api/v1/loans                      list applications (paginated)
    POST /api/v1/loans                      create application (idempotent)
    GET  /api/v1/loans/<id>                 get application detail
    POST /api/v1/loans/<id>/repayments      post repayment (idempotent)

ID semantic: <id> in every /loans/* path is an application.id. The
repayment endpoint resolves the disbursed loan via
Loan.application_id == application.id. This makes the URL namespace
uniform (all /loans/<id> refer to the same entity), at the cost of
diverging from the web path /loans/accounts/<loan_id>/repay. The
divergence is deliberate; the API is a new surface and can choose
consistency over web-path mirroring.

Loans not derived from an application (a future direct-loan flow per the
Loan model docstring) cannot be repaid via this endpoint. That flow does
not exist in Phase 8.3; noting here so a future contributor sees the
boundary.

Permissions: loans.read for GETs, loans.apply for POST create,
loans.repay for POST repayment. Loan product CRUD, application review
and approve, disbursement, write-off, and restructuring are web-only in
Phase 8.3 -- not in README L433.

Transaction boundary: application_service.create() commits internally
(application_service.py:151). repayment_service.post() uses SELECT ...
FOR UPDATE, does not commit; the route owns the boundary and must
commit on success and roll back on error.

Amount is Decimal-parsed at the route then re-validated by the service.
Responses serialize Decimal as string.

View functions are prefixed (list_loan_applications, create_loan_application,
get_loan_application, create_loan_repayment) for Flask's per-blueprint
uniqueness constraint, following the pattern from shares.py in commit 8.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from flask import g, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from ....extensions import db
from ....tenants.loans.models import Loan, LoanApplication
from ....tenants.loans.services import (
    application_service,
    repayment_service,
)
from ....tenants.loans.services.application_service import ApplicationError
from ....tenants.loans.services.loan_service import LoanServiceError
from ..blueprint import bp
from ..errors import api_error
from ..middleware import api_require_permission, idempotent, paginate

# ===========================================================================
# Serialization
# ===========================================================================


def _application_to_dict(app_obj: LoanApplication) -> dict:
    amt = app_obj.requested_amount
    created = getattr(app_obj, "created_at", None)
    submitted = getattr(app_obj, "submitted_at", None)
    reviewed = getattr(app_obj, "reviewed_at", None)
    approved = getattr(app_obj, "approved_at", None)
    return {
        "id": app_obj.id,
        "member_id": app_obj.member_id,
        "product_id": app_obj.product_id,
        "requested_amount": str(amt),
        "requested_term_months": app_obj.requested_term_months,
        "purpose": app_obj.purpose,
        "status": app_obj.status,
        "created_at": created.isoformat() if created else None,
        "submitted_at": submitted.isoformat() if submitted else None,
        "reviewed_at": reviewed.isoformat() if reviewed else None,
        "approved_at": approved.isoformat() if approved else None,
    }


def _loan_to_dict(loan: Loan) -> dict:
    return {
        "id": loan.id,
        "application_id": loan.application_id,
        "member_id": loan.member_id,
        "product_id": loan.product_id,
        "principal": str(loan.principal),
        "balance_principal": str(loan.balance_principal),
        "balance_interest": str(loan.balance_interest),
        "balance_penalty": str(loan.balance_penalty),
        "balance_credit": str(loan.balance_credit),
        "status": loan.status,
        "days_past_due": loan.days_past_due,
    }


# ===========================================================================
# Error mapping
# ===========================================================================


def _application_error_response(exc: ApplicationError):
    msg = str(exc) or "application error"
    if "not found" in msg.lower():
        return api_error(404, code="not_found", message=msg)
    return api_error(422, code="application_error", message=msg)


# ===========================================================================
# Request validation
# ===========================================================================


def _require_int(body, field):
    raw = body.get(field)
    if raw is None:
        return None, api_error(422, code=f"missing_{field}", message=f"{field} is required.")
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, api_error(422, code=f"invalid_{field}", message=f"{field} must be an integer.")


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


@bp.route("/loans", methods=["GET"])
@jwt_required()
@api_require_permission("loans.read")
def list_loan_applications():
    status = request.args.get("status") or None
    member_id = request.args.get("member_id", type=int)

    q = LoanApplication.query.filter(LoanApplication.tenant_id == int(g.tenant.id))
    if status is not None:
        q = q.filter(LoanApplication.status == status)
    if member_id is not None:
        q = q.filter(LoanApplication.member_id == member_id)
    q = q.order_by(LoanApplication.created_at.desc())

    envelope = paginate(q)
    envelope["items"] = [_application_to_dict(a) for a in envelope["items"]]
    return jsonify(envelope), 200


@bp.route("/loans", methods=["POST"])
@jwt_required()
@api_require_permission("loans.apply")
@idempotent()
def create_loan_application():
    body = request.get_json(silent=True) or {}

    member_id, err = _require_int(body, "member_id")
    if err:
        return err
    product_id, err = _require_int(body, "product_id")
    if err:
        return err
    term, err = _require_int(body, "requested_term_months")
    if err:
        return err

    amount, err = _parse_amount({"amount": body.get("requested_amount")})
    if err:
        return err

    try:
        application = application_service.create(
            member_id=member_id,
            product_id=product_id,
            requested_amount=amount,
            requested_term_months=term,
            purpose=body.get("purpose"),
        )
    except ApplicationError as exc:
        return _application_error_response(exc)

    # application_service.create commits internally -- no explicit commit here.
    return jsonify({"item": _application_to_dict(application)}), 201


@bp.route("/loans/<int:application_id>", methods=["GET"])
@jwt_required()
@api_require_permission("loans.read")
def get_loan_application(application_id: int):
    application = db.session.get(LoanApplication, application_id)
    if application is None or int(application.tenant_id) != int(g.tenant.id):
        return api_error(404, code="not_found", message="Loan application not found.")
    return jsonify({"item": _application_to_dict(application)}), 200


@bp.route("/loans/<int:application_id>/repayments", methods=["POST"])
@jwt_required()
@api_require_permission("loans.repay")
@idempotent()
def create_loan_repayment(application_id: int):
    application = db.session.get(LoanApplication, application_id)
    if application is None or int(application.tenant_id) != int(g.tenant.id):
        return api_error(404, code="not_found", message="Loan application not found.")

    loan = (
        Loan.query.filter(Loan.application_id == application_id)
        .filter(Loan.tenant_id == int(g.tenant.id))
        .first()
    )
    if loan is None:
        return api_error(
            404,
            code="no_disbursed_loan",
            message="No disbursed loan for this application.",
        )

    body = request.get_json(silent=True) or {}
    amount, err = _parse_amount(body)
    if err:
        return err

    try:
        loan = repayment_service.post(
            loan,
            amount=amount,
            posting_date=date.today(),
            actor_id=getattr(current_user, "id", None),
        )
    except LoanServiceError as exc:
        # Release the FOR UPDATE lock from repayment_service.post.
        db.session.rollback()
        return api_error(422, code="repayment_failed", message=str(exc))

    # repayment_service.post uses flush() but does not commit; the route
    # owns the transaction boundary.
    db.session.commit()
    return jsonify({"item": _loan_to_dict(loan)}), 201
