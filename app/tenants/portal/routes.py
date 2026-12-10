"""Portal routes (ADR-0050 section 3.1).

Authentication routes (login/verify/logout) and member-facing data
routes. All non-auth routes are gated by @portal_login_required. Data
reads go through the ORM, which applies the tenant filter and RLS
automatically. Cross-member access returns 404 (do not leak existence),
matching the bank/journal_adjustments convention.
"""

from flask import abort, current_app, flash, g, redirect, render_template, url_for

from app.extensions import csrf, db
from app.tenants.loans.models import Loan
from app.tenants.loans.services import application_service, guarantor_service, product_service
from app.tenants.loans.services.application_service import ApplicationError
from app.tenants.loans.services.guarantor_consent_service import GuarantorConsentService
from app.tenants.loans.services.guarantor_service import GuarantorError
from app.tenants.savings.models import SavingsAccount
from app.tenants.shares.models import ShareAccount

from .blueprint import bp
from .context import (
    clear_member_session,
    get_current_member,
    peek_pending_member_no,
    pop_pending_member_no,
    set_member_session,
    set_pending_member_no,
)
from .decorators import portal_login_required
from .forms import (
    PortalGuarantorForm,
    PortalLoanApplicationForm,
    PortalLoginForm,
    PortalVerifyForm,
)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


@bp.route("/login", methods=["GET", "POST"])
def login():
    form = PortalLoginForm()

    # A member portal login requires a tenant context: OtpService
    # looks up the member by member_no scoped to the current tenant
    # (RLS). If g.tenant is None (e.g. a mistyped subdomain that does
    # not resolve to any tenant), OtpService.send silently no-ops --
    # no MemberOtp row, no SMS, but the anti-enumeration flash still
    # says "code sent". Reject early with a clear message instead of
    # lying to the member.
    tenant = getattr(g, "tenant", None)
    if tenant is None:
        flash(
            "This portal URL is not configured for any SACCO. " "Check the address and try again.",
            "danger",
        )
        return render_template("portal/login.html", form=form)

    if form.validate_on_submit():
        member_no = (form.member_no.data or "").strip()
        # Silent on any failure (unknown member, rate limit, no tenant
        # context). No enumeration oracle - same response either way.
        try:
            from app.tenants.identity.services.otp_service import OtpService

            OtpService.send(member_no)
        except Exception:
            pass

        set_pending_member_no(member_no)
        flash(
            "If that member number is registered, a code has been sent " "to the phone on file.",
            "info",
        )
        return redirect(url_for("portal.verify"))

    return render_template("portal/login.html", form=form)


@bp.route("/verify", methods=["GET", "POST"])
def verify():
    # Same guard as login: verify calls OtpService.verify which is
    # tenant-scoped. Without a resolved tenant, every code fails as
    # "invalid" even if the pending member_no is correct.
    tenant = getattr(g, "tenant", None)
    if tenant is None:
        flash(
            "This portal URL is not configured for any SACCO.",
            "danger",
        )
        return redirect(url_for("portal.login"))

    member_no = peek_pending_member_no()
    if not member_no:
        flash("Enter your member number to receive a code.", "warning")
        return redirect(url_for("portal.login"))

    form = PortalVerifyForm()
    if form.validate_on_submit():
        member_id = None
        try:
            from app.tenants.identity.services.otp_service import OtpService

            member_id = OtpService.verify(member_no, (form.code.data or "").strip())
        except Exception:
            member_id = None

        if member_id is None:
            flash(
                "That code is invalid or has expired. Try again or request " "a new one.",
                "danger",
            )
        else:
            set_member_session(member_id)
            pop_pending_member_no()
            return redirect(url_for("portal.dashboard"))

    return render_template("portal/verify.html", form=form, member_no=member_no)


@bp.route("/logout", methods=["POST"])
@csrf.exempt
def logout():
    """Idempotent POST logout. CSRF-exempt: only side effect is clearing
    this session's portal keys. A CSRF attack can at worst force a logout.
    Exempting avoids a chicken-and-egg (expired user has no CSRF token)."""
    clear_member_session()
    flash("Signed out.", "info")
    return redirect(url_for("portal.login"))


# ---------------------------------------------------------------------------
# Dashboard + data routes
# ---------------------------------------------------------------------------


@bp.route("/")
@portal_login_required
def dashboard():
    member = get_current_member()
    savings_count = SavingsAccount.query.filter_by(member_id=member.id).count()
    shares_count = ShareAccount.query.filter_by(member_id=member.id).count()
    loans = Loan.query.filter_by(member_id=member.id).all()
    active_loans = [l for l in loans if l.status in ("active", "in_arrears")]
    return render_template(
        "portal/dashboard.html",
        member=member,
        savings_count=savings_count,
        shares_count=shares_count,
        loans_count=len(loans),
        active_loans_count=len(active_loans),
    )


@bp.route("/savings")
@portal_login_required
def savings():
    member = get_current_member()
    accounts = SavingsAccount.query.filter_by(member_id=member.id).order_by(SavingsAccount.id).all()
    return render_template("portal/savings.html", member=member, accounts=accounts)


@bp.route("/shares")
@portal_login_required
def shares():
    member = get_current_member()
    accounts = ShareAccount.query.filter_by(member_id=member.id).order_by(ShareAccount.id).all()
    return render_template("portal/shares.html", member=member, accounts=accounts)


@bp.route("/loans")
@portal_login_required
def loans():
    member = get_current_member()
    loan_rows = Loan.query.filter_by(member_id=member.id).order_by(Loan.id.desc()).all()
    applications = application_service.list_for_member(member.id)
    return render_template(
        "portal/loans.html",
        member=member,
        loans=loan_rows,
        applications=applications,
    )


@bp.route("/loans/new", methods=["GET", "POST"])
@portal_login_required
def loan_apply():
    member = get_current_member()
    products = product_service.list_products(active_only=True)
    if not products:
        flash(
            "No loan products are currently available. Contact the branch.",
            "warning",
        )
        return redirect(url_for("portal.loans"))

    form = PortalLoanApplicationForm()
    form.product_id.choices = [(p.id, f"{p.name} ({p.code})") for p in products]
    if form.validate_on_submit():
        try:
            app_obj = application_service.create(
                member_id=member.id,
                product_id=int(form.product_id.data),
                requested_amount=form.requested_amount.data,
                requested_term_months=int(form.requested_term_months.data),
                purpose=(form.purpose.data or "").strip() or None,
            )
            flash(
                f"Application #{app_obj.id} created. The branch will "
                f"contact you to complete the guarantee step.",
                "success",
            )
            return redirect(url_for("portal.loans"))
        except ApplicationError as exc:
            flash(exc.message or exc.code, "danger")
    return render_template(
        "portal/loan_apply.html",
        form=form,
        member=member,
        products=products,
    )


@bp.route("/loans/<int:loan_id>")
@portal_login_required
def loan_detail(loan_id):
    member = get_current_member()
    loan = Loan.query.filter_by(id=loan_id, member_id=member.id).first()
    if loan is None:
        abort(404)
    return render_template("portal/loan_detail.html", member=member, loan=loan)


# ---------------------------------------------------------------------------
# Portal loan applications (Phase 8.2.2)
# ---------------------------------------------------------------------------


def _load_member_application(app_id: int):
    """Return the current member's draft-or-later application, or None.

    Uses application_service.get() (tenant-scoped) then narrows by
    member_id. Cross-member access returns None -> route aborts 404
    (bank/journal_adjustments convention - do not leak existence).
    """
    member = get_current_member()
    application = application_service.get(int(app_id))
    if application is None or application.member_id != member.id:
        return None, member
    return application, member


@bp.route("/applications/<int:app_id>")
@portal_login_required
def loan_application_detail(app_id):
    application, member = _load_member_application(app_id)
    if application is None:
        abort(404)
    # Resolve product via service boundary instead of direct import
    from app.tenants.loans.models import LoanProduct as _LP

    product = db.session.get(_LP, application.product_id)
    guarantors = guarantor_service.list_for_application(application.id)

    # Resolve guarantor member_no/name for display
    from app.tenants.members.models import Member as _M

    g_rows = []
    for guarantor in guarantors:
        gm = db.session.get(_M, guarantor.member_id)
        g_rows.append({"guarantor": guarantor, "member": gm})

    form = PortalGuarantorForm()
    return render_template(
        "portal/loan_application_detail.html",
        member=member,
        application=application,
        product=product,
        guarantors=g_rows,
        form=form,
    )


@bp.route("/applications/<int:app_id>/guarantors", methods=["POST"])
@portal_login_required
def loan_guarantor_add(app_id):
    application, member = _load_member_application(app_id)
    if application is None:
        abort(404)

    form = PortalGuarantorForm()
    if not form.validate_on_submit():
        for _field, errs in form.errors.items():
            for e in errs:
                flash(e, "danger")
        return redirect(url_for("portal.loan_application_detail", app_id=app_id))

    from app.tenants.members.models import Member as _M

    lookup = _M.query.filter_by(member_no=(form.member_no.data or "").strip()).first()
    if lookup is None:
        flash("No member found with that member number.", "danger")
        return redirect(url_for("portal.loan_application_detail", app_id=app_id))

    try:
        guarantor = guarantor_service.add(
            application,
            member_id=lookup.id,
            pledged_amount=form.pledged_amount.data,
            actor_id=None,
        )
    except GuarantorError as exc:
        flash(exc.message or exc.code, "danger")
        return redirect(url_for("portal.loan_application_detail", app_id=app_id))

    # Guarantor added. Enqueue the consent SMS next (best-effort,
    # matching fine_service/loan_service pattern: the domain op
    # commits even if the SMS layer hiccups). Unlike fine_applied,
    # this SMS is load-bearing for the applicant (without it the
    # guarantor cannot consent), so a failure is surfaced via flash
    # warning in addition to being logged.
    sms_sent = False
    try:
        plaintext, token_row = GuarantorConsentService.issue_for(guarantor)
        consent_url = url_for(
            "portal.guarantor_consent_view",
            token=plaintext,
            _external=True,
        )
        from app.tenants.notifications.services.sms_service import SmsService

        SmsService.enqueue(
            member=lookup,
            event_code="guarantor_consent",
            context={
                "applicant_name": f"{member.first_name} {member.last_name}",
                "consent_url": consent_url,
                "expires_days": str(GuarantorConsentService.TTL.days),
            },
            dedupe_key=f"guarantor_consent:{token_row.id}",
            critical=True,
        )
        db.session.commit()
        sms_sent = True
    except Exception:
        current_app.logger.exception(
            "PortalGuarantor: consent SMS enqueue failed for guarantor %s "
            "(guarantor still added)",
            guarantor.id,
        )

    if sms_sent:
        flash(
            f"Guarantor added: {lookup.member_no}. They'll receive an SMS shortly.",
            "success",
        )
    else:
        flash(
            f"Guarantor added: {lookup.member_no}, but the consent SMS could not be sent.",
            "warning",
        )

    return redirect(url_for("portal.loan_application_detail", app_id=app_id))


@bp.route("/applications/<int:app_id>/guarantors/<int:guarantor_id>/remove", methods=["POST"])
@portal_login_required
def loan_guarantor_remove(app_id, guarantor_id):
    application, member = _load_member_application(app_id)
    if application is None:
        abort(404)

    try:
        guarantor_service.remove(application, guarantor_id=int(guarantor_id))
        flash("Guarantor removed.", "success")
    except GuarantorError as exc:
        flash(exc.message or exc.code, "danger")

    return redirect(url_for("portal.loan_application_detail", app_id=app_id))


# ---------------------------------------------------------------------------
# Guarantor SMS consent (Phase 8.2.3, ADR-0050 R7 D3)
# ---------------------------------------------------------------------------


@bp.route("/guarantor/<token>", methods=["GET"])
def guarantor_consent_view(token):
    """Render the consent confirmation page. Read-only; never mutates."""
    from app.core.tenancy.context import get_tenant_id
    from app.tenants.loans.models import LoanApplication
    from app.tenants.loans.services.guarantor_consent_service import (
        GuarantorConsentService,
    )
    from app.tenants.members.models import Member

    tenant_id = get_tenant_id()
    if tenant_id is None:
        abort(404)

    lookup = GuarantorConsentService.validate(token, tenant_id)
    if lookup.outcome == "not_found" or lookup.guarantor is None:
        abort(404)

    application = db.session.get(LoanApplication, lookup.guarantor.application_id)
    applicant = db.session.get(Member, application.member_id) if application else None

    return render_template(
        "portal/guarantor_consent.html",
        lookup=lookup,
        token=token,
        application=application,
        applicant=applicant,
        decision=None,
    )


@bp.route("/guarantor/<token>/accept", methods=["POST"])
@csrf.exempt
def guarantor_consent_accept(token):
    return _process_consent(token, "accepted")


@bp.route("/guarantor/<token>/decline", methods=["POST"])
@csrf.exempt
def guarantor_consent_decline(token):
    return _process_consent(token, "declined")


def _process_consent(token, decision):
    from app.core.tenancy.context import get_tenant_id
    from app.tenants.loans.models import LoanApplication
    from app.tenants.loans.services.guarantor_consent_service import (
        GuarantorConsentService,
    )
    from app.tenants.members.models import Member

    tenant_id = get_tenant_id()
    if tenant_id is None:
        abort(404)

    result = GuarantorConsentService.record_decision(token, decision, tenant_id)
    if result.outcome == "not_found":
        abort(404)

    application = (
        db.session.get(LoanApplication, result.guarantor.application_id)
        if result.guarantor
        else None
    )
    applicant = db.session.get(Member, application.member_id) if application else None

    # Auto-submit when the final required guarantor accepts (ADR-0050 R7 D5).
    # Best-effort: the guarantor's consent is already durable; a submit
    # failure (not enough guarantors yet, product now inactive, savings
    # dropped) is logged but does not fail this response. The applicant
    # will see the outstanding reason in the portal.
    #
    # Only run on the fresh-accept path: repeat-accept means the decision
    # was already recorded and submit was already attempted; conflict and
    # expired paths carry no new decision to trigger a submit.
    if decision == "accepted" and result.outcome == "fresh" and application is not None:
        try:
            application_service.submit(application, actor_id=None)
        except ApplicationError as exc:
            # Expected while waiting on more guarantors, or when a prior
            # accept already submitted the application (invalid_state).
            # Log anything else at warning - the applicant needs to see
            # it, and staff can act on it.
            if exc.code not in (
                "insufficient_accepted_guarantors",
                "invalid_state_transition",
            ):
                current_app.logger.warning(
                    "PortalConsent: auto-submit failed for app %s: %s",
                    application.id,
                    exc.code,
                )

    status = 200
    if result.outcome == "conflict":
        status = 409
    elif result.outcome == "expired":
        status = 410

    body = render_template(
        "portal/guarantor_consent.html",
        lookup=result,
        token=token,
        application=application,
        applicant=applicant,
        decision=decision,
    )
    return body, status
