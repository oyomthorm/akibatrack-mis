"""JSON bridge for the Flutter client (ADR-0050 R6).

Preview endpoints under /portal/api/* so the Flutter member-portal app
can talk to the real Flask backend before Phase 8.3's REST API v1 is
built. These reuse the same session-cookie auth as the HTML portal:
Flask session is populated by `set_member_session` on verify, and every
data route uses `@portal_api_login_required` (returns 401 JSON, not
redirect).

When Phase 8.3 lands, these get replaced by /api/v1/* with JWT auth.
The Flutter `ApiClient` interface does not change; only the concrete
implementation (HttpApiClient) points at different URLs and swaps
cookies for Bearer tokens.

Endpoints:
  POST /portal/api/login       body {member_no}
  POST /portal/api/verify      body {code}
  POST /portal/api/logout
  GET  /portal/api/me
  GET  /portal/api/savings
  GET  /portal/api/shares
  GET  /portal/api/loans                 list applications + loans
  POST /portal/api/loans                 create draft application
  GET  /portal/api/products              active loan products
"""

from decimal import Decimal

from flask import jsonify, request
from sqlalchemy import text as _sqltext

from app.extensions import csrf, db

from .blueprint import bp
from .context import (
    clear_member_session,
    get_current_member,
    peek_pending_member_no,
    pop_pending_member_no,
    set_member_session,
    set_pending_member_no,
)
from .decorators import portal_api_login_required


def _member_dict(member) -> dict:
    return {
        "id": member.id,
        "member_no": member.member_no,
        "first_name": member.first_name,
        "last_name": member.last_name,
    }


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


@bp.route("/api/login", methods=["POST"])
@csrf.exempt
def api_login():
    """Trigger OTP delivery. Always returns 200 (anti-enumeration).

    Unknown member_no: OtpService.send silently no-ops, we still set
    the pending key and return ok. The front end always proceeds to
    /verify regardless.
    """
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    data = request.get_json(silent=True) or {}
    member_no = (data.get("member_no") or "").strip()
    if not member_no:
        return jsonify({"ok": False, "error": "missing_member_no"}), 400
    try:
        from app.tenants.identity.services.otp_service import OtpService

        OtpService.send(member_no)
    except Exception:
        pass
    set_pending_member_no(member_no)
    return jsonify({"ok": True})


@bp.route("/api/verify", methods=["POST"])
@csrf.exempt
def api_verify():
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    member_no = peek_pending_member_no()
    if not member_no:
        return jsonify({"ok": False, "error": "no_pending_login"}), 401
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    if len(code) != 6 or not code.isdigit():
        return jsonify({"ok": False, "error": "invalid_code"}), 401
    member_id = None
    try:
        from app.tenants.identity.services.otp_service import OtpService

        member_id = OtpService.verify(member_no, code)
    except Exception:
        member_id = None
    if member_id is None:
        return jsonify({"ok": False, "error": "invalid_code"}), 401
    set_member_session(member_id)
    pop_pending_member_no()
    from app.tenants.members.models import Member

    member = db.session.get(Member, member_id)
    if member is None:
        return jsonify({"ok": False, "error": "member_not_found"}), 500
    return jsonify({"ok": True, "member": _member_dict(member)})


@bp.route("/api/logout", methods=["POST"])
@csrf.exempt
def api_logout():
    clear_member_session()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Member data
# ---------------------------------------------------------------------------


@bp.route("/api/me")
@portal_api_login_required
def api_me():
    member = get_current_member()
    from app.tenants.loans.models import Loan
    from app.tenants.savings.models import SavingsAccount
    from app.tenants.shares.models import ShareAccount

    savings_count = SavingsAccount.query.filter_by(member_id=member.id).count()
    shares_count = ShareAccount.query.filter_by(member_id=member.id).count()
    loan_rows = Loan.query.filter_by(member_id=member.id).all()
    active_loans = [l for l in loan_rows if l.status in ("active", "in_arrears")]
    return jsonify(
        {
            "ok": True,
            "member": _member_dict(member),
            "savings_count": savings_count,
            "shares_count": shares_count,
            "loans_count": len(loan_rows),
            "active_loans_count": len(active_loans),
        }
    )


@bp.route("/api/savings")
@portal_api_login_required
def api_savings():
    member = get_current_member()
    from app.tenants.savings.models import SavingsAccount

    accounts = SavingsAccount.query.filter_by(member_id=member.id).order_by(SavingsAccount.id).all()
    return jsonify(
        {
            "ok": True,
            "accounts": [
                {
                    "id": a.id,
                    "account_no": a.account_no,
                    "product_name": a.product.name if a.product else None,
                    "balance": str(a.balance),
                    "status": a.status,
                }
                for a in accounts
            ],
        }
    )


@bp.route("/api/shares")
@portal_api_login_required
def api_shares():
    member = get_current_member()
    from app.tenants.shares.models import ShareAccount

    accounts = ShareAccount.query.filter_by(member_id=member.id).order_by(ShareAccount.id).all()
    return jsonify(
        {
            "ok": True,
            "accounts": [
                {
                    "id": a.id,
                    "product_id": a.product_id,
                    "product_name": a.product.name if a.product else None,
                    "shares_held": a.shares_held,
                    "par_value": (str(a.product.par_value) if a.product else None),
                    "opened_at": (a.opened_at.strftime("%Y-%m-%d") if a.opened_at else None),
                }
                for a in accounts
            ],
        }
    )


# ---------------------------------------------------------------------------
# Loans
# ---------------------------------------------------------------------------


@bp.route("/api/loans", methods=["GET"])
@portal_api_login_required
def api_loans_list():
    member = get_current_member()
    from app.tenants.loans.models import Loan
    from app.tenants.loans.services import application_service

    loan_rows = Loan.query.filter_by(member_id=member.id).order_by(Loan.id.desc()).all()
    applications = application_service.list_for_member(member.id)

    return jsonify(
        {
            "ok": True,
            "applications": [
                {
                    "id": a.id,
                    "requested_amount": str(a.requested_amount),
                    "requested_term_months": a.requested_term_months,
                    "status": a.status,
                    "created_at": (a.created_at.strftime("%Y-%m-%d") if a.created_at else None),
                }
                for a in applications
            ],
            "loans": [
                {
                    "id": l.id,
                    "principal": str(l.principal),
                    "balance_principal": str(l.balance_principal),
                    "balance_interest": str(l.balance_interest),
                    "balance_penalty": str(l.balance_penalty),
                    "status": l.status,
                }
                for l in loan_rows
            ],
        }
    )


@bp.route("/api/loans", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_loans_create():
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    data = request.get_json(silent=True) or {}

    try:
        product_id = int(data.get("product_id"))
        amount = Decimal(str(data.get("amount")))
        term = int(data.get("term_months"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_input"}), 400

    purpose = (data.get("purpose") or "").strip() or None

    # Optional idempotency (Phase 8.5a, prerequisite for PWA queue).
    # The mobile Flutter app submits once per user tap and can omit
    # the key -- behavior is unchanged. The PWA offline queue always
    # sends a key so a network-failure retry does not double-create
    # the application. ADR-0050 R11 candidate: consider requiring
    # the key once the PWA queue is GA.
    idem_key = (data.get("idempotency_key") or "").strip()
    use_reservation = bool(idem_key)
    idem_ns = None
    if use_reservation:
        from app.core.utils.idempotency import reserve_key

        idem_ns = f"portal-loan-apply:{member.id}"
        if not reserve_key(idem_ns, idem_key):
            return jsonify(
                {
                    "ok": False,
                    "error": "idempotency_conflict",
                    "message": "Already processed. Refresh to see the application.",
                }
            ), 409

    try:
        from app.tenants.loans.services import application_service
        from app.tenants.loans.services.application_service import ApplicationError

        try:
            app_obj = application_service.create(
                member_id=member.id,
                product_id=product_id,
                requested_amount=amount,
                requested_term_months=term,
                purpose=purpose,
            )
        except ApplicationError as exc:
            if use_reservation:
                from app.redis_client import redis_client

                redis_client.raw().delete(f"idem:{idem_ns}:{idem_key}")
            return jsonify(
                {
                    "ok": False,
                    "error": exc.code,
                    "message": exc.message,
                }
            ), 400
    except Exception as exc:
        if use_reservation:
            from app.redis_client import redis_client

            redis_client.raw().delete(f"idem:{idem_ns}:{idem_key}")
        return jsonify(
            {
                "ok": False,
                "error": "server_error",
                "message": str(exc),
            }
        ), 500

    # Auto-submit on create (S64-1). The mobile "Submit Application" UX
    # and the PWA offline queue both expect the application to land in the
    # submitted queue; without this, every portal-created application stays
    # in draft awaiting staff intervention. Products requiring guarantors
    # can't complete submission yet (guarantor rows don't exist at this
    # point), so ApplicationError from that check soft-drafts: return 200
    # with submitted=False and warning=<message>, keeping the draft for
    # staff to complete at a branch. Any other exception rolls back the
    # submit-in-progress transaction (create()'s prior commit is already
    # durable, so no data is lost).
    _submitted = False
    _submit_warning = None
    try:
        application_service.submit(app_obj, actor_id=None)
        _submitted = True
    except ApplicationError as exc:
        _submit_warning = exc.message
    except Exception:
        db.session.rollback()
        if use_reservation:
            from app.redis_client import redis_client

            redis_client.raw().delete(f"idem:{idem_ns}:{idem_key}")
        raise
    from app.tenants.loans.models import LoanProduct as _LP

    _p = db.session.get(_LP, app_obj.product_id) if app_obj.product_id else None
    _requires = (getattr(_p, "requires_guarantors", 0) or 0) if _p else 0

    return jsonify(
        {
            "ok": True,
            "submitted": _submitted,
            "warning": _submit_warning,
            "application": {
                "id": app_obj.id,
                "requested_amount": str(app_obj.requested_amount),
                "requested_term_months": app_obj.requested_term_months,
                "status": app_obj.status,
                "requires_guarantors": _requires,
                "created_at": (
                    app_obj.created_at.strftime("%Y-%m-%d") if app_obj.created_at else None
                ),
            },
        }
    )


# ---------------------------------------------------------------------------
# Loan products
# ---------------------------------------------------------------------------


@bp.route("/api/products")
@portal_api_login_required
def api_products():
    from app.tenants.loans.services import product_service

    products = product_service.list_products(active_only=True)
    return jsonify(
        {
            "ok": True,
            "products": [
                {
                    "id": p.id,
                    "code": p.code,
                    "name": p.name,
                    "min_amount": str(p.min_amount),
                    "max_amount": str(p.max_amount),
                    "min_term_months": p.min_term_months,
                    "max_term_months": p.max_term_months,
                    "requires_guarantors": p.requires_guarantors,
                }
                for p in products
            ],
        }
    )


# ---------------------------------------------------------------------------
# Loan detail + application detail
# ---------------------------------------------------------------------------


@bp.route("/api/loans/<int:loan_id>")
@portal_api_login_required
def api_loan_detail(loan_id: int):
    member = get_current_member()
    from app.tenants.loans.models import Loan, LoanTransaction

    loan = Loan.query.filter_by(id=loan_id, member_id=member.id).first()
    if loan is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    txns = (
        LoanTransaction.query.filter_by(loan_id=loan.id)
        .order_by(LoanTransaction.posted_at.desc())
        .limit(20)
        .all()
    )

    return jsonify(
        {
            "ok": True,
            "loan": {
                "id": loan.id,
                "principal": str(loan.principal),
                "interest_rate": str(loan.interest_rate),
                "interest_method": loan.interest_method,
                "schedule_frequency": loan.schedule_frequency,
                "term_months": loan.term_months,
                "status": loan.status,
                "balance_principal": str(loan.balance_principal),
                "balance_interest": str(loan.balance_interest),
                "balance_penalty": str(loan.balance_penalty),
                "balance_credit": str(loan.balance_credit),
                "days_past_due": loan.days_past_due,
            },
            "transactions": [
                {
                    "id": t.id,
                    "kind": t.kind,
                    "amount": str(t.amount),
                    "posted_at": t.posted_at.isoformat() if t.posted_at else None,
                }
                for t in txns
            ],
        }
    )


@bp.route("/api/applications/<int:app_id>")
@portal_api_login_required
def api_application_detail(app_id: int):
    member = get_current_member()
    from app.tenants.loans.models import LoanApplication, LoanProduct
    from app.tenants.members.models import Member as _GM

    app_obj = LoanApplication.query.filter_by(id=app_id, member_id=member.id).first()
    if app_obj is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    _p = db.session.get(LoanProduct, app_obj.product_id) if app_obj.product_id else None
    _required = (getattr(_p, "requires_guarantors", 0) or 0) if _p else 0
    _accepted = sum(1 for _g in app_obj.guarantors if _g.status == "accepted")

    def _guarantor_view(_g):
        _m = db.session.get(_GM, _g.member_id)
        return {
            "id": _g.id,
            "member_no": _m.member_no if _m else None,
            "member_name": (f"{_m.first_name} {_m.last_name}".strip() if _m else None),
            "pledged_amount": str(_g.pledged_amount),
            "status": _g.status,
        }

    return jsonify(
        {
            "ok": True,
            "application": {
                "id": app_obj.id,
                "requested_amount": str(app_obj.requested_amount),
                "requested_term_months": app_obj.requested_term_months,
                "purpose": app_obj.purpose,
                "status": app_obj.status,
                "created_at": app_obj.created_at.isoformat() if app_obj.created_at else None,
                "submitted_at": app_obj.submitted_at.isoformat() if app_obj.submitted_at else None,
                "reviewed_at": app_obj.reviewed_at.isoformat() if app_obj.reviewed_at else None,
                "approved_at": app_obj.approved_at.isoformat() if app_obj.approved_at else None,
                "review_notes": app_obj.review_notes,
                "requires_guarantors": _required,
                "accepted_guarantors": _accepted,
                "guarantors": [_guarantor_view(_g) for _g in app_obj.guarantors],
            },
        }
    )


# ---------------------------------------------------------------------------
# Shares purchase
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Guarantor management (mobile-facing; parity with the HTML portal routes)
# ---------------------------------------------------------------------------


@bp.route("/api/applications/<int:app_id>/guarantors", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_application_guarantor_add(app_id: int):
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    data = request.get_json(silent=True) or {}
    member_no = (data.get("member_no") or "").strip()
    if not member_no:
        return jsonify({"ok": False, "error": "missing_member_no"}), 400

    from decimal import ROUND_CEILING as _RC, Decimal as _Dec

    from flask import current_app as _ca, url_for as _url_for

    from app.tenants.loans.models import LoanApplication, LoanProduct
    from app.tenants.loans.services import guarantor_service
    from app.tenants.loans.services.guarantor_consent_service import GuarantorConsentService
    from app.tenants.loans.services.guarantor_service import GuarantorError
    from app.tenants.members.models import Member

    app_obj = LoanApplication.query.filter_by(
        id=app_id,
        member_id=member.id,
    ).first()
    if app_obj is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    if app_obj.status != "draft":
        return jsonify(
            {
                "ok": False,
                "error": "not_draft",
                "message": "Guarantors can only be added while the application is in draft.",
            }
        ), 409

    product = db.session.get(LoanProduct, app_obj.product_id)
    if product is None:
        return jsonify({"ok": False, "error": "product_missing"}), 500

    required = product.requires_guarantors or 0
    if required <= 0:
        return jsonify(
            {
                "ok": False,
                "error": "no_guarantors_required",
                "message": "This product does not require guarantors.",
            }
        ), 422

    pledge = (_Dec(str(app_obj.requested_amount)) / _Dec(required)).quantize(
        _Dec("0.01"),
        rounding=_RC,
    )

    lookup = Member.query.filter_by(member_no=member_no).first()
    if lookup is None:
        return jsonify(
            {
                "ok": False,
                "error": "member_not_found",
                "message": "No member found with that member number.",
            }
        ), 404

    try:
        guarantor = guarantor_service.add(
            app_obj,
            member_id=lookup.id,
            pledged_amount=pledge,
            actor_id=None,
        )
    except GuarantorError as exc:
        return jsonify(
            {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
            }
        ), 400

    _sms_sent = False
    try:
        _plaintext, _token_row = GuarantorConsentService.issue_for(guarantor)
        _consent_url = _url_for(
            "portal.guarantor_consent_view",
            token=_plaintext,
            _external=True,
        )
        from app.tenants.notifications.services.sms_service import SmsService

        SmsService.enqueue(
            member=lookup,
            event_code="guarantor_consent",
            context={
                "applicant_name": f"{member.first_name} {member.last_name}",
                "consent_url": _consent_url,
                "expires_days": str(GuarantorConsentService.TTL.days),
            },
            dedupe_key=f"guarantor_consent:{_token_row.id}",
            critical=True,
        )
        db.session.commit()
        _sms_sent = True
    except Exception:
        _ca.logger.exception(
            "PortalAPI: consent SMS enqueue failed for guarantor %s " "(guarantor still added)",
            guarantor.id,
        )

    accepted = sum(1 for _g in app_obj.guarantors if _g.status == "accepted")
    return jsonify(
        {
            "ok": True,
            "guarantor": {
                "id": guarantor.id,
                "member_no": lookup.member_no,
                "member_name": f"{lookup.first_name} {lookup.last_name}".strip(),
                "pledged_amount": str(guarantor.pledged_amount),
                "status": guarantor.status,
            },
            "sms_sent": _sms_sent,
            "accepted_guarantors": accepted,
            "requires_guarantors": required,
        }
    ), 200


@bp.route("/api/applications/<int:app_id>/guarantors/<int:guarantor_id>", methods=["DELETE"])
@portal_api_login_required
@csrf.exempt
def api_application_guarantor_remove(app_id: int, guarantor_id: int):
    member = get_current_member()
    from app.tenants.loans.models import LoanApplication, LoanProduct
    from app.tenants.loans.services import guarantor_service
    from app.tenants.loans.services.guarantor_service import GuarantorError

    app_obj = LoanApplication.query.filter_by(
        id=app_id,
        member_id=member.id,
    ).first()
    if app_obj is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    try:
        guarantor_service.remove(app_obj, guarantor_id=int(guarantor_id))
    except GuarantorError as exc:
        return jsonify(
            {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
            }
        ), 400

    _product = db.session.get(LoanProduct, app_obj.product_id) if app_obj.product_id else None
    _req = (getattr(_product, "requires_guarantors", 0) or 0) if _product else 0
    _acc = sum(1 for _g in app_obj.guarantors if _g.status == "accepted")
    return jsonify(
        {
            "ok": True,
            "accepted_guarantors": _acc,
            "requires_guarantors": _req,
        }
    ), 200


@bp.route("/api/applications/<int:app_id>/submit", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_application_submit(app_id: int):
    member = get_current_member()
    from app.tenants.loans.models import LoanApplication
    from app.tenants.loans.services import application_service
    from app.tenants.loans.services.application_service import ApplicationError

    app_obj = LoanApplication.query.filter_by(
        id=app_id,
        member_id=member.id,
    ).first()
    if app_obj is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    try:
        application_service.submit(app_obj, actor_id=None)
    except ApplicationError as exc:
        return jsonify(
            {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
            }
        ), 422

    return jsonify(
        {
            "ok": True,
            "application": {"id": app_obj.id, "status": app_obj.status},
        }
    ), 200


# ---------------------------------------------------------------------------
# Shares purchase
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Guarantor incoming requests (mobile-facing; parity with the HTML consent
# flow at routes.py:_process_consent)
# ---------------------------------------------------------------------------


@bp.route("/api/guarantor/requests", methods=["GET"])
@portal_api_login_required
def api_guarantor_requests_list():
    member = get_current_member()
    from app.tenants.loans.models import LoanApplication
    from app.tenants.loans.services import guarantor_service
    from app.tenants.members.models import Member as _GM

    all_g = guarantor_service.list_for_guarantor(member.id)
    pending = [g for g in all_g if g.status == "proposed"]

    def _view(g):
        app_obj = db.session.get(LoanApplication, g.application_id)
        borrower = db.session.get(_GM, app_obj.member_id) if app_obj else None
        return {
            "id": g.id,
            "status": g.status,
            "pledged_amount": str(g.pledged_amount),
            "created_at": g.created_at.isoformat() if g.created_at else None,
            "loan": {
                "application_id": app_obj.id if app_obj else None,
                "requested_amount": str(app_obj.requested_amount) if app_obj else None,
                "requested_term_months": app_obj.requested_term_months if app_obj else None,
                "purpose": app_obj.purpose if app_obj else None,
                "borrower_name": (
                    f"{borrower.first_name} {borrower.last_name}".strip() if borrower else None
                ),
                "borrower_no": borrower.member_no if borrower else None,
            },
        }

    return jsonify(
        {
            "ok": True,
            "count": len(pending),
            "requests": [_view(g) for g in pending],
        }
    ), 200


@bp.route("/api/guarantor/requests/<int:request_id>", methods=["GET"])
@portal_api_login_required
def api_guarantor_requests_detail(request_id: int):
    member = get_current_member()
    from app.tenants.loans.models import LoanApplication, LoanGuarantor
    from app.tenants.members.models import Member as _GM

    g = LoanGuarantor.query.filter_by(
        id=request_id,
        member_id=member.id,
    ).first()
    if g is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    app_obj = db.session.get(LoanApplication, g.application_id)
    borrower = db.session.get(_GM, app_obj.member_id) if app_obj else None

    return jsonify(
        {
            "ok": True,
            "request": {
                "id": g.id,
                "status": g.status,
                "pledged_amount": str(g.pledged_amount),
                "created_at": g.created_at.isoformat() if g.created_at else None,
                "loan": {
                    "application_id": app_obj.id if app_obj else None,
                    "requested_amount": str(app_obj.requested_amount) if app_obj else None,
                    "requested_term_months": app_obj.requested_term_months if app_obj else None,
                    "purpose": app_obj.purpose if app_obj else None,
                    "borrower_name": (
                        f"{borrower.first_name} {borrower.last_name}".strip() if borrower else None
                    ),
                    "borrower_no": borrower.member_no if borrower else None,
                },
            },
        }
    ), 200


@bp.route("/api/guarantor/requests/<int:request_id>/accept", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_guarantor_requests_accept(request_id: int):
    member = get_current_member()
    from datetime import UTC as _UTC, datetime as _dt

    from flask import current_app as _ca

    from app.tenants.loans.models import (
        GuarantorConsentToken,
        LoanApplication,
        LoanGuarantor,
    )
    from app.tenants.loans.services import application_service, guarantor_service
    from app.tenants.loans.services.application_service import ApplicationError
    from app.tenants.loans.services.guarantor_service import GuarantorError

    g = LoanGuarantor.query.filter_by(
        id=request_id,
        member_id=member.id,
    ).first()
    if g is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    if g.status != "proposed":
        return jsonify(
            {
                "ok": False,
                "error": "already_decided",
                "message": f"Guarantor request is in {g.status!r} state.",
            }
        ), 409

    try:
        guarantor_service.accept(g, actor_id=None)
    except GuarantorError as exc:
        return jsonify(
            {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
            }
        ), 400

    # Invalidate any outstanding SMS consent tokens so a subsequent link
    # click returns repeat/conflict at record_decision time instead of
    # racing the already-accepted state.
    GuarantorConsentToken.query.filter_by(
        guarantor_id=g.id,
        used_at=None,
    ).update({"used_at": _dt.now(_UTC)})
    db.session.commit()

    # Auto-submit on final accept (ADR-0050 R7 D5) -- mirrors
    # routes.py:_process_consent L473-L492.
    application = db.session.get(LoanApplication, g.application_id)
    if application is not None:
        try:
            application_service.submit(application, actor_id=None)
        except ApplicationError as exc:
            if exc.code not in (
                "insufficient_accepted_guarantors",
                "invalid_state_transition",
            ):
                _ca.logger.warning(
                    "PortalAPI guarantor accept: auto-submit failed for " "app %s: %s",
                    application.id,
                    exc.code,
                )

    return jsonify(
        {
            "ok": True,
            "guarantor": {
                "id": g.id,
                "status": g.status,
                "pledged_amount": str(g.pledged_amount),
            },
            "application": {
                "id": application.id if application else None,
                "status": application.status if application else None,
            },
        }
    ), 200


@bp.route("/api/guarantor/requests/<int:request_id>/decline", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_guarantor_requests_decline(request_id: int):
    member = get_current_member()
    from datetime import UTC as _UTC, datetime as _dt

    from app.tenants.loans.models import GuarantorConsentToken, LoanGuarantor
    from app.tenants.loans.services import guarantor_service
    from app.tenants.loans.services.guarantor_service import GuarantorError

    g = LoanGuarantor.query.filter_by(
        id=request_id,
        member_id=member.id,
    ).first()
    if g is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    if g.status != "proposed":
        return jsonify(
            {
                "ok": False,
                "error": "already_decided",
                "message": f"Guarantor request is in {g.status!r} state.",
            }
        ), 409

    try:
        guarantor_service.decline(g, actor_id=None)
    except GuarantorError as exc:
        return jsonify(
            {
                "ok": False,
                "error": exc.code,
                "message": exc.message,
            }
        ), 400

    GuarantorConsentToken.query.filter_by(
        guarantor_id=g.id,
        used_at=None,
    ).update({"used_at": _dt.now(_UTC)})
    db.session.commit()

    return jsonify(
        {
            "ok": True,
            "guarantor": {
                "id": g.id,
                "status": g.status,
                "pledged_amount": str(g.pledged_amount),
            },
        }
    ), 200


# ---------------------------------------------------------------------------
# Shares purchase
# ---------------------------------------------------------------------------


@bp.route("/api/shares/purchase", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_shares_purchase():
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415

    data = request.get_json(silent=True) or {}

    key = (data.get("idempotency_key") or "").strip()
    if not key:
        return jsonify(
            {
                "ok": False,
                "error": "missing_idempotency_key",
                "message": "idempotency_key is required for money movement.",
            }
        ), 400

    try:
        account_id = int(data.get("account_id"))
        shares = int(data.get("shares"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_input"}), 400

    if shares <= 0:
        return jsonify(
            {
                "ok": False,
                "error": "invalid_shares",
                "message": "shares must be a positive integer.",
            }
        ), 422

    from app.core.utils.idempotency import reserve_key
    from app.redis_client import redis_client
    from app.tenants.shares.models import ShareAccount
    from app.tenants.shares.services import transaction_service
    from app.tenants.shares.services.transaction_service import SharesError

    account = ShareAccount.query.filter_by(
        id=account_id,
        member_id=member.id,
    ).first()
    if account is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    namespace = f"portal-shares:{member.id}"
    if not reserve_key(namespace, key):
        return jsonify(
            {
                "ok": False,
                "error": "idempotency_conflict",
                "message": "Already processed. Refresh to see the current balance.",
            }
        ), 409

    try:
        txn = transaction_service.purchase(
            account_id=account_id,
            shares=shares,
            actor_id=None,  # Portal member has no User row (ADR-0050 §2.1)
        )
    except SharesError as exc:
        db.session.rollback()
        redis_client.raw().delete(f"idem:{namespace}:{key}")
        return jsonify(
            {
                "ok": False,
                "error": getattr(exc, "code", "purchase_failed"),
                "message": str(exc),
            }
        ), 422

    db.session.commit()
    return jsonify(
        {
            "ok": True,
            "transaction": {
                "id": txn.id,
                "kind": txn.kind,
                "shares": txn.shares,
                "amount": str(txn.amount),
                "posted_at": txn.posted_at.isoformat() if txn.posted_at else None,
            },
            "account": {
                "id": account.id,
                "shares_held": account.shares_held,
                "par_value": (str(account.product.par_value) if account.product else None),
            },
        }
    )


# ---------------------------------------------------------------------------
# Loan repayment
# ---------------------------------------------------------------------------


@bp.route("/api/loans/<int:loan_id>/repayments", methods=["POST"])
@portal_api_login_required
@csrf.exempt
def api_loan_repayment(loan_id: int):
    """Submit a repayment REQUEST. Does not post the transaction.

    Mirrors POST /api/savings/{deposit,withdraw}: submits a pending row
    for teller approval. The actual posting happens in
    /api/teller/loan-repayment-requests/<id>/approve, which calls
    repayment_service.post().

    NOTE: idempotency reservation is kept (unlike the savings endpoints,
    which require the key but do not currently reserve it — a separate
    gap tracked in debt). Removing it here would regress the existing
    protection against double-submission.
    """
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415

    data = request.get_json(silent=True) or {}

    key = (data.get("idempotency_key") or "").strip()
    if not key:
        return jsonify(
            {
                "ok": False,
                "error": "missing_idempotency_key",
                "message": "idempotency_key is required for money movement.",
            }
        ), 400

    try:
        amount = Decimal(str(data.get("amount")))
    except (TypeError, ValueError, ArithmeticError):
        return jsonify({"ok": False, "error": "invalid_amount"}), 400

    if amount <= 0:
        return jsonify(
            {
                "ok": False,
                "error": "invalid_amount",
                "message": "amount must be positive.",
            }
        ), 422

    from app.core.utils.idempotency import reserve_key
    from app.redis_client import redis_client
    from app.tenants.loans.models import Loan
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    loan = Loan.query.filter_by(id=loan_id, member_id=member.id).first()
    if loan is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    namespace = f"portal-loan-repay:{member.id}"
    if not reserve_key(namespace, key):
        return jsonify(
            {
                "ok": False,
                "error": "idempotency_conflict",
                "message": "Already processed. Refresh to see the current balance.",
            }
        ), 409

    try:
        req = lrrs.submit_repayment(
            loan_id=loan_id,
            amount=amount,
            member_id=member.id,
        )
        return jsonify(
            {
                "ok": True,
                "status": "pending",
                "request_id": req["id"],
                "amount": req["amount"],
                "message": "Repayment request submitted for approval",
            }
        ), 200
    except lrrs.LoanRepaymentRequestError as e:
        db.session.rollback()
        redis_client.raw().delete(f"idem:{namespace}:{key}")
        _msg = str(e)
        _status = 422 if "not_repayable" in _msg else 400
        return jsonify({"ok": False, "error": _msg}), _status
    except Exception as e:
        db.session.rollback()
        redis_client.raw().delete(f"idem:{namespace}:{key}")
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# Savings transaction history
# ---------------------------------------------------------------------------


@bp.route("/api/savings/<int:account_id>/transactions")
@portal_api_login_required
def api_savings_transactions(account_id: int):
    member = get_current_member()
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    account = SavingsAccount.query.filter_by(
        id=account_id,
        member_id=member.id,
    ).first()
    if account is None:
        return jsonify({"ok": False, "error": "not_found"}), 404

    txns = (
        SavingsTransaction.query.filter_by(account_id=account.id)
        .order_by(SavingsTransaction.posted_at.desc())
        .limit(20)
        .all()
    )

    return jsonify(
        {
            "ok": True,
            "account": {
                "id": account.id,
                "account_no": account.account_no,
                "product_name": account.product.name if account.product else None,
                "balance": str(account.balance),
                "status": account.status,
            },
            "transactions": [
                {
                    "id": t.id,
                    "kind": t.kind,
                    "amount": str(t.amount),
                    "balance_after": str(t.balance_after),
                    "posted_at": t.posted_at.isoformat() if t.posted_at else None,
                    "notes": t.notes,
                    "is_reversed": t.is_reversed,
                }
                for t in txns
            ],
        }
    )


@bp.route("/api/savings/deposit", methods=["POST"])
@csrf.exempt
@portal_api_login_required
def api_savings_deposit():
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    data = request.get_json()

    key = data.get("idempotency_key")
    if not key:
        return jsonify({"ok": False, "error": "missing_idempotency_key"}), 400

    try:
        amount = Decimal(str(data.get("amount")))
        account_id = int(data.get("account_id", 1))  # Default to 1 for demo
    except (ValueError, TypeError, ArithmeticError):
        # ArithmeticError covers decimal.InvalidOperation for malformed amount strings.
        return jsonify({"ok": False, "error": "invalid_input"}), 400

    from app.tenants.savings.services import savings_request_service as srs

    try:
        req = srs.submit_deposit(
            account_id=account_id,
            amount=amount,
            member_id=member.id,
        )
        return jsonify(
            {
                "ok": True,
                "status": "pending",
                "request_id": req["id"],
                "amount": req["amount"],
                "message": "Deposit request submitted for approval",
            }
        ), 200
    except srs.SavingsRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.route("/api/savings/withdraw", methods=["POST"])
@csrf.exempt
@portal_api_login_required
def api_savings_withdraw():
    member = get_current_member()
    if not request.is_json:
        return jsonify({"ok": False, "error": "json_required"}), 415
    data = request.get_json()

    key = data.get("idempotency_key")
    if not key:
        return jsonify({"ok": False, "error": "missing_idempotency_key"}), 400

    try:
        amount = Decimal(str(data.get("amount")))
        account_id = int(data.get("account_id", 1))
    except (ValueError, TypeError, ArithmeticError):
        # ArithmeticError covers decimal.InvalidOperation for malformed amount strings.
        return jsonify({"ok": False, "error": "invalid_input"}), 400

    from app.tenants.savings.services import savings_request_service as srs

    try:
        req = srs.submit_withdrawal(
            account_id=account_id,
            amount=amount,
            member_id=member.id,
        )
        return jsonify(
            {
                "ok": True,
                "status": "pending",
                "request_id": req["id"],
                "amount": req["amount"],
                "message": "Withdrawal request submitted for approval",
            }
        ), 200
    except srs.SavingsRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


def _tenant_user_id(tenant_id):
    """Return any valid users.id for the tenant, or None.
    savings_transactions.posted_by_user_id FKs to users, not members."""
    from sqlalchemy import text as _sqltext

    from app.extensions import db as _db

    try:
        return _db.session.execute(
            _sqltext("SELECT id FROM users WHERE tenant_id = :tid ORDER BY id LIMIT 1"),
            {"tid": tenant_id},
        ).scalar()
    except Exception:
        return None


@bp.route("/api/savings/requests", methods=["GET"])
@portal_api_login_required
def api_savings_requests_list():
    """List this member's pending/recent savings requests."""
    member = get_current_member()
    from app.tenants.savings.services import savings_request_service as srs

    try:
        items = srs.list_member_requests(member_id=member.id, tenant_id=member.tenant_id)
        return jsonify({"ok": True, "requests": items}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============================================================================
# Teller endpoints — savings request approval queue
#
# Auth: In dev, requires X-Admin-Key: dev-teller + X-Tenant: <slug>.
#       In prod, replace the auth block with @login_required + @requires_permission("savings.approve").
#       The endpoints skip member-session auth entirely because tellers are
#       staff (flask-login) users, not portal members.
# ============================================================================


def _teller_resolve_tenant():
    """Resolve tenant_id from X-Tenant header. Returns (tenant_id, error_response)."""
    slug = (request.headers.get("X-Tenant") or "").strip()
    if not slug:
        return None, (jsonify({"ok": False, "error": "missing_tenant_header"}), 400)
    row = db.session.execute(
        _sqltext("SELECT id FROM tenants WHERE slug = :s"),
        {"s": slug},
    ).fetchone()
    if row is None:
        return None, (jsonify({"ok": False, "error": "tenant_not_found"}), 404)
    return row[0], None


@bp.route("/api/teller/savings-requests", methods=["GET"])
@csrf.exempt
def api_teller_savings_requests_list():
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "transactions.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    from app.tenants.savings.services import savings_request_service as srs

    try:
        items = srs.list_pending(tenant_id=tenant_id)
        return jsonify({"ok": True, "requests": items}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.route("/api/teller/savings-requests/<int:req_id>/approve", methods=["POST"])
@csrf.exempt
def api_teller_approve_savings_request(req_id):
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "transactions.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "teller_approval").strip()
    from app.tenants.savings.services import savings_request_service as srs

    try:
        result = srs.approve(
            request_id=req_id,
            tenant_id=tenant_id,
            approver_user_id=None,
            reason=reason,
        )
        return jsonify(result), 200
    except srs.SavingsRequestNotFound as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except srs.SavingsRequestNotPending as e:
        return jsonify({"ok": False, "error": str(e)}), 409
    except srs.SavingsRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.route("/api/teller/savings-requests/<int:req_id>/reject", methods=["POST"])
@csrf.exempt
def api_teller_reject_savings_request(req_id):
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "transactions.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "no_reason").strip()
    from app.tenants.savings.services import savings_request_service as srs

    try:
        result = srs.reject(
            request_id=req_id,
            tenant_id=tenant_id,
            approver_user_id=None,
            reason=reason,
        )
        return jsonify(result), 200
    except srs.SavingsRequestNotFound as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except srs.SavingsRequestNotPending as e:
        return jsonify({"ok": False, "error": str(e)}), 409
    except srs.SavingsRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============================================================================
# Member-facing: my loan repayment requests
# ============================================================================


@bp.route("/api/loans/requests", methods=["GET"])
@portal_api_login_required
def api_loan_repayment_requests_list():
    """List this member's pending/recent loan repayment requests."""
    member = get_current_member()
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    try:
        items = lrrs.list_member_requests(member_id=member.id, tenant_id=member.tenant_id)
        return jsonify({"ok": True, "requests": items}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============================================================================
# Teller endpoints — loan repayment request approval queue
#
# Auth is inlined per route via has_permission(); tenant resolution via _teller_resolve_tenant
# defined above for savings.
# ============================================================================


@bp.route("/api/teller/loan-repayment-requests", methods=["GET"])
@csrf.exempt
def api_teller_loan_repayment_requests_list():
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "loans.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    try:
        items = lrrs.list_pending(tenant_id=tenant_id)
        return jsonify({"ok": True, "requests": items}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.route("/api/teller/loan-repayment-requests/<int:req_id>/approve", methods=["POST"])
@csrf.exempt
def api_teller_approve_loan_repayment_request(req_id):
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "loans.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "teller_approval").strip()
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    try:
        result = lrrs.approve(
            request_id=req_id,
            tenant_id=tenant_id,
            approver_user_id=None,
            reason=reason,
        )
        return jsonify(result), 200
    except lrrs.LoanRepaymentRequestNotFound as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except lrrs.LoanRepaymentRequestNotPending as e:
        return jsonify({"ok": False, "error": str(e)}), 409
    except lrrs.LoanRepaymentRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.route("/api/teller/loan-repayment-requests/<int:req_id>/reject", methods=["POST"])
@csrf.exempt
def api_teller_reject_loan_repayment_request(req_id):
    from flask_login import current_user

    from app.core.security.rbac import has_permission

    if not (current_user.is_authenticated and has_permission(current_user, "loans.approve")):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    tenant_id, err = _teller_resolve_tenant()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "no_reason").strip()
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    try:
        result = lrrs.reject(
            request_id=req_id,
            tenant_id=tenant_id,
            approver_user_id=None,
            reason=reason,
        )
        return jsonify(result), 200
    except lrrs.LoanRepaymentRequestNotFound as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    except lrrs.LoanRepaymentRequestNotPending as e:
        return jsonify({"ok": False, "error": str(e)}), 409
    except lrrs.LoanRepaymentRequestError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
