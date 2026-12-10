"""Pure formatting primitives (Phase C extraction, s139).

Stdlib-only: two decimal-string helpers used by Jinja filters and report
generators. Flask-coupled feature_enabled and app-wiring install_jinja_filters
stay in app/core/utils/formatters.py -- they need FeatureService (per-tenant)
or a Flask app, respectively.
"""

from decimal import ROUND_HALF_UP, Decimal


def money(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def ugx(x) -> str:
    try:
        return f"UGX {money(x):,.2f}"
    except Exception:
        return "UGX 0.00"


__all__ = ["money", "ugx"]
