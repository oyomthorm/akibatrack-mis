"""
Signup wizard routes.

Three-step flow:
    1. GET/POST /start   — organisation details
    2. GET/POST /admin   — admin account details
    3. GET/POST /confirm — review + create

Plus:
    GET  /done           — success page
    GET  /verify/<token> — email verification + provisioning
    GET  /verify-sent    — "check your email" page
"""

from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user

from ...extensions import limiter
from ...platform.plans.services.plan_service import PlanService
from ...platform.tenants.services.signup_service import (
    SignupService,
    SignupServiceError,
)
from .blueprint import bp
from .forms import Step1Form, Step2Form, Step3Form
from .services.email_service import VerificationEmailService
from .services.verification_service import VerificationService
from .services.wizard_service import WizardService

# ---------------------------------------------------------------------------
# Landing (public)
# ---------------------------------------------------------------------------


@bp.route("/")
def landing():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    return render_template("onboarding/landing.html")


# ---------------------------------------------------------------------------
# Step 1 — organisation
# ---------------------------------------------------------------------------


@bp.route("/start", methods=["GET", "POST"])
@limiter.limit("30/minute")
def step1():
    form = Step1Form()
    if form.validate_on_submit():
        WizardService.stage_step1(form)
        return redirect(url_for("onboarding.step2"))

    if request.method == "GET":
        state = WizardService.get_state()
        for field_name in ("name", "slug", "edition", "legal_name", "umra_license_no", "tin"):
            if state.get(field_name):
                getattr(form, field_name).data = state[field_name]

    return render_template(
        "onboarding/step1.html",
        form=form,
        step=1,
        wizard=WizardService.get_state(),
    )


# ---------------------------------------------------------------------------
# Step 2 — admin account
# ---------------------------------------------------------------------------


@bp.route("/admin", methods=["GET", "POST"])
@limiter.limit("30/minute")
def step2():
    if not WizardService.has_step1():
        flash("Please start by entering your SACCO details.", "warning")
        return redirect(url_for("onboarding.step1"))

    form = Step2Form()
    if form.validate_on_submit():
        WizardService.stage_step2(form)
        return redirect(url_for("onboarding.step3"))

    if request.method == "GET":
        state = WizardService.get_state()
        for field_name in ("admin_full_name", "admin_email", "admin_phone"):
            if state.get(field_name):
                getattr(form, field_name).data = state[field_name]

    return render_template(
        "onboarding/step2.html",
        form=form,
        step=2,
        wizard=WizardService.get_state(),
    )


# ---------------------------------------------------------------------------
# Step 3 — review + create
# ---------------------------------------------------------------------------


@bp.route("/confirm", methods=["GET", "POST"])
@limiter.limit("10/minute")
def step3():
    if not WizardService.has_step2():
        flash("Please complete the previous steps first.", "warning")
        return redirect(url_for("onboarding.step1"))

    plans = PlanService.list_public()
    form = Step3Form()
    form.plan_code.choices = [
        (p.code, f"{p.name} — up to {p.max_members} members") for p in plans
    ] or [("free", "Free")]

    state = WizardService.get_state()
    if request.method == "GET" and state.get("plan_code"):
        form.plan_code.data = state["plan_code"]

    if request.method == "POST":
        token = request.form.get("cf-turnstile-response")
        if not VerificationService.verify_turnstile(token, request.remote_addr):
            flash("Anti-bot verification failed. Please try again.", "danger")
            return render_template(
                "onboarding/step3.html",
                form=form,
                step=3,
                wizard=state,
                plan_map={p.code: p for p in plans},
            )

    if form.validate_on_submit():
        WizardService.stage_step3(form)
        state = WizardService.get_state()

        # The password was not staged. The user re-enters it here.
        password = request.form.get("password") or ""
        if len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
            return render_template(
                "onboarding/step3.html",
                form=form,
                step=3,
                wizard=state,
                plan_map={p.code: p for p in plans},
            )

        # Merge password into staged data
        state["admin_password"] = password

        require_verification = current_app.config.get("SIGNUP_REQUIRE_EMAIL_VERIFICATION", True)

        try:
            if require_verification:
                signup, plaintext_token = SignupService.create_pending_signup(
                    form_data=state,
                    ip_address=request.remote_addr,
                    user_agent=request.headers.get("User-Agent"),
                )
                VerificationEmailService.send(signup, plaintext_token)
                WizardService.clear()
                return redirect(url_for("onboarding.verify_sent", email=signup.admin_email))
            else:
                # Dev: provision immediately
                tenant = SignupService.create_signup(form_data=state, actor_id=None)
                WizardService.clear()
                return redirect(url_for("onboarding.done", slug=tenant.slug))
        except SignupServiceError as e:
            flash(str(e), "danger")
            return render_template(
                "onboarding/step3.html",
                form=form,
                step=3,
                wizard=state,
                plan_map={p.code: p for p in plans},
            )

    return render_template(
        "onboarding/step3.html",
        form=form,
        step=3,
        wizard=state,
        plan_map={p.code: p for p in plans},
    )


# ---------------------------------------------------------------------------
# Verify-sent — "check your email"
# ---------------------------------------------------------------------------


@bp.route("/verify-sent")
def verify_sent():
    email = request.args.get("email", "")
    return render_template("onboarding/verify_sent.html", email=email)


# ---------------------------------------------------------------------------
# Verify — click from email
# ---------------------------------------------------------------------------


@bp.route("/verify/<token>")
def verify(token):
    signup = SignupService.find_pending_by_token(token)
    if not signup:
        abort(404)
    if signup.status == "provisioned":
        # Already provisioned; send them to success page
        return redirect(url_for("onboarding.done", slug=""))
    try:
        tenant = SignupService.verify_and_provision(signup)
    except SignupServiceError as e:
        flash(str(e), "danger")
        return redirect(url_for("onboarding.landing"))
    return redirect(url_for("onboarding.done", slug=tenant.slug))


# ---------------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------------


@bp.route("/done")
def done():
    slug = request.args.get("slug", "")
    return render_template("onboarding/done.html", slug=slug)
