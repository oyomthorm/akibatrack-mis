"""Compatibility shim. Pure formatters moved to sacco_mis_core.formatters (s139).

Flask-coupled feature_enabled and install_jinja_filters remain here --
they need FeatureService (deferred import) and a Flask app, respectively.
The pure money/ugx functions travel with the shared core.
"""

from sacco_mis_core.formatters import money, ugx

__all__ = [
    "feature_enabled",
    "install_jinja_filters",
    "money",
    "ugx",
]


def feature_enabled(flag: str) -> bool:
    """Template-visible feature-flag check.

    Reads the resolved flag state for the current tenant via
    FeatureService, matching what @require_feature() consults at
    route level. Templates use this to hide links whose routes
    would otherwise 404 for the tenant's edition (e.g. a
    moneylender tenant has savings=False, shares=False).

    Resolution order (per FeatureService): per-tenant override
    row -> FLAG_DEFAULTS_BY_EDITION -> FeatureSpec.default -> False.
    """
    from flask import has_app_context

    from app.tenants.features.services.feature_service import FeatureService

    if not has_app_context():
        # feature_enabled is a Jinja template global; every template
        # render has an app context. Reaching this branch means a caller
        # is using the helper outside Flask entirely -- almost certainly
        # a bug, but preserving the historical safe default avoids
        # turning an off-Flask call into a raise. Debt [93]: the prior
        # `except Exception: return False` masked unrelated bugs; this
        # explicit check is the only legitimate degrade path, and any
        # real exception from FeatureService.is_enabled now propagates.
        return False

    return bool(FeatureService.is_enabled(flag))


def install_jinja_filters(app):
    app.jinja_env.filters["ugx"] = ugx
    app.jinja_env.filters["money"] = money

    # Edition vocabulary (ADR-0053 D14, Phase 10.5b). Templates call
    # {{ member_label() }} / {{ member_label_plural() }}; see
    # app/core/utils/member_labels.py for the edition map.
    from .member_labels import member_label, member_label_plural

    app.jinja_env.globals["member_label"] = member_label
    app.jinja_env.globals["member_label_plural"] = member_label_plural

    # Cross-tenant member vocabulary (debt [86]). Used by
    # platform-admin views that render tenant-scoped labels for
    # an arbitrary tenant. See member_labels.tenant_member_label().
    from app.core.utils.member_labels import (
        tenant_member_label,
        tenant_member_label_plural,
    )

    app.jinja_env.globals["tenant_member_label"] = tenant_member_label
    app.jinja_env.globals["tenant_member_label_plural"] = tenant_member_label_plural

    # Edition helpers (ADR-0053 D10). Templates select the sidebar
    # branch with edition_in('group'); feature_enabled('savings')
    # / feature_enabled('shares') hides edition-scoped links whose
    # routes 404 via @require_feature.
    from app.core.editions import current_edition, edition_in

    app.jinja_env.globals["current_edition"] = current_edition
    app.jinja_env.globals["edition_in"] = edition_in
    app.jinja_env.globals["feature_enabled"] = feature_enabled
