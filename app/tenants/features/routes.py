"""
Features routes — tenant admin UI for feature flags, plus test-only
routes for exercising the `@require_feature` decorator.

    GET  /features/                  — list all flags with current state
    POST /features/<flag>/toggle     — toggle a tenant-manageable flag

Test-only routes (registered directly on the app when TESTING=True):

    GET /__test/feature-gated        — requires api_access
    GET /__test/unknown-flag         — requires a non-existent flag

These are registered on the app instead of as a blueprint because
Flask forbids registering blueprints after the app has handled its
first request, and the test suite cannot guarantee ordering.
"""

from flask import flash, jsonify, redirect, render_template, url_for
from flask_login import login_required

from ...core.security.features import require_feature
from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import ToggleFeatureForm
from .permissions import FEATURES_READ, FEATURES_WRITE
from .registry import get as get_spec
from .services.feature_service import FeatureError, FeatureService


@bp.route("/")
@login_required
@require_permission(FEATURES_READ)
def index():
    rows = FeatureService.list_for_tenant()
    toggle_form = ToggleFeatureForm()
    return render_template(
        "features/list.html",
        rows=rows,
        toggle_form=toggle_form,
    )


@bp.route("/<flag>/toggle", methods=["POST"])
@login_required
@require_permission(FEATURES_WRITE)
def toggle(flag: str):
    spec = get_spec(flag)
    if spec is None:
        flash(f"Unknown feature flag {flag!r}.", "danger")
        return redirect(url_for("features.index"))

    if not spec.manageable_by_tenant:
        flash(
            f"{spec.label} is controlled by your plan and cannot be " f"changed here.",
            "warning",
        )
        return redirect(url_for("features.index"))

    form = ToggleFeatureForm()
    if form.validate_on_submit():
        try:
            FeatureService.set_flag(flag, bool(form.enabled.data))
        except FeatureError as e:
            flash(e.message, "danger")
        else:
            state = "enabled" if form.enabled.data else "disabled"
            flash(f"{spec.label} {state}.", "success")

    return redirect(url_for("features.index"))


# ---------------------------------------------------------------------------
# Test-only routes
# ---------------------------------------------------------------------------


def register_test_routes(app):
    """Register routes used only by the test suite.

    Called from create_app() when TESTING=True. Registered directly
    on the app (not as a blueprint) so that no fixture has to add
    routes after the first request. Idempotent: guarded by a marker
    on the app so re-registration is a no-op.
    """
    if getattr(app, "_feature_test_routes_registered", False):
        return
    app._feature_test_routes_registered = True

    @app.route("/__test/feature-gated", methods=["GET"])
    @login_required
    @require_feature("api_access")
    def _test_feature_gated():
        return jsonify({"ok": True})

    @app.route("/__test/unknown-flag", methods=["GET"])
    @login_required
    @require_feature("this_flag_does_not_exist")
    def _test_feature_unknown():
        return jsonify({"ok": True})
