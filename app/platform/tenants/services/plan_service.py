"""Minimal plan definitions; expanded in Phase 1 billing work."""

PLANS = {
    "free": {"max_members": 50, "features": ["core"]},
    "standard": {"max_members": 500, "features": ["core", "sms"]},
    "premium": {"max_members": 2000, "features": ["core", "sms", "api", "custom_domain"]},
    "enterprise": {
        "max_members": 100000,
        "features": ["core", "sms", "api", "custom_domain", "on_prem"],
    },
}


class PlanService:
    @staticmethod
    def for_tenant(tenant) -> dict:
        return PLANS.get(tenant.plan, PLANS["free"])
