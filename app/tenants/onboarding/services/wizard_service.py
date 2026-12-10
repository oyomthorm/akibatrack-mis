"""
Session-backed wizard state.

State is kept in the Flask session under `signup_wizard`. It survives
across requests but is discarded when the session ends. Nothing is
written to the database until the final step.

The session data is intentionally minimal — never passwords.
"""

from typing import Any

from flask import session

SESSION_KEY = "signup_wizard"


class WizardService:
    @staticmethod
    def get_state() -> dict:
        return dict(session.get(SESSION_KEY) or {})

    @staticmethod
    def set_state(data: dict) -> None:
        session[SESSION_KEY] = data
        session.modified = True

    @staticmethod
    def update(step_data: dict) -> None:
        state = WizardService.get_state()
        state.update(step_data)
        WizardService.set_state(state)

    @staticmethod
    def clear() -> None:
        session.pop(SESSION_KEY, None)
        session.modified = True

    @staticmethod
    def has_step1() -> bool:
        s = WizardService.get_state()
        return bool(s.get("name") and s.get("slug") and s.get("edition"))

    @staticmethod
    def has_step2() -> bool:
        s = WizardService.get_state()
        return bool(WizardService.has_step1() and s.get("admin_email"))

    @staticmethod
    def stage_step1(form) -> None:
        WizardService.update(
            {
                "name": form.name.data.strip(),
                "slug": form.slug.data.strip().lower(),
                "edition": form.edition.data,
                "legal_name": (form.legal_name.data or "").strip() or None,
                "umra_license_no": (form.umra_license_no.data or "").strip() or None,
                "tin": (form.tin.data or "").strip() or None,
            }
        )

    @staticmethod
    def stage_step2(form) -> None:
        # Password is NOT stored in the session. It is re-entered on the
        # confirm step and used only for provisioning.
        WizardService.update(
            {
                "admin_full_name": form.admin_full_name.data.strip(),
                "admin_email": form.admin_email.data.strip().lower(),
                "admin_phone": (form.admin_phone.data or "").strip() or None,
            }
        )

    @staticmethod
    def stage_step3(form) -> None:
        WizardService.update(
            {
                "plan_code": form.plan_code.data,
            }
        )

    @staticmethod
    def to_context() -> dict[str, Any]:
        return WizardService.get_state()
