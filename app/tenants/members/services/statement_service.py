"""Member statement and membership card (docs/04 §11).

Both documents are rendered as HTML with print CSS. The browser's
print dialog (or "Save as PDF") produces the PDF. A dedicated
server-side PDF pipeline belongs in Phase 5, alongside GL
statements and regulatory returns.

What the statement contains (Phase 2):
  1. Header: SACCO name, member number, member name, statement date.
  2. Member details: contact, joined date, branch, status.
  3. KYC summary: whether the policy is satisfied.
  4. Account summary: a placeholder for Phase 3.

What the card contains (Phase 2):
  - SACCO name and (optional) logo.
  - Member name and member number.
  - Photo, if one is on file.
  - Issue date.
  - A QR code encoding the member number.
  - Deliberately NOT: NIN, phone, address.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import current_app

from app.platform.tenants.models import Tenant
from app.tenants.members.services.beneficiary_service import (
    BeneficiaryService,
)
from app.tenants.members.services.document_service import (
    DocumentService,
)
from app.tenants.members.services.kyc_service import (
    KycError,
    KycService,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.members.services.next_of_kin_service import (
    NextOfKinService,
)
from app.tenants.organization.models import Branch


class StatementError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class StatementService:
    # ------------------------------------------------------------------
    # Context assembly
    # ------------------------------------------------------------------

    @classmethod
    def statement_context(cls, member, reveal_pii: bool) -> dict:
        """Build the template context for the member statement."""
        tenant = cls._tenant(member.tenant_id)
        branch = cls._branch(member.branch_id)

        kyc_status = cls._kyc_status(member)
        policy = MemberService.policy_for_tenant(member.tenant_id)

        nin = MemberService.reveal_nin(member) if reveal_pii else MemberService.masked_nin(member)
        phone = (
            MemberService.reveal_phone(member) if reveal_pii else MemberService.masked_phone(member)
        )

        return {
            "generated_at": datetime.now(UTC),
            "reveal_pii": reveal_pii,
            "tenant": tenant,
            "branch": branch,
            "member": member,
            "nin_display": nin,
            "phone_display": phone,
            "kyc": {
                "satisfied": kyc_status["satisfied"],
                "outstanding": kyc_status["outstanding"],
                "policy": policy,
            },
            "kin": NextOfKinService.list_for_member(member),
            "beneficiaries": BeneficiaryService.list_for_member(member),
            "beneficiary_total": BeneficiaryService.total_shares(member),
            # Placeholder: Phase 3 will fill this with savings totals,
            # Phase 4 with loans, Phase 5 with GL-based balances.
            "accounts": {
                "placeholder": True,
                "savings_balance": None,
                "shares_value": None,
                "loans_outstanding": None,
            },
        }

    @classmethod
    def card_context(cls, member) -> dict:
        """Build the template context for the membership card."""
        tenant = cls._tenant(member.tenant_id)

        # Find the most recent photo, if any.
        photo = None
        for doc in DocumentService.list_for_member(member):
            if doc.kind == "photo":
                photo = doc
                break

        qr_svg = cls._qr_svg(member.member_no)

        return {
            "generated_at": datetime.now(UTC),
            "tenant": tenant,
            "member": member,
            "photo": photo,
            "qr_svg": qr_svg,
        }

    @staticmethod
    def _qr_svg(data: str) -> str | None:
        """Return an inline SVG for a QR code, or None if qrcode is
        not installed.

        The QR encodes the member number. A verification URL is a
        Phase 8 or later enhancement; the number alone is sufficient
        for Phase 2 check-in workflows.
        """
        try:
            import qrcode
            import qrcode.image.svg
        except ImportError:
            return None

        factory = qrcode.image.svg.SvgPathImage
        img = qrcode.make(
            data,
            image_factory=factory,
            box_size=10,
            border=1,
        )
        import io

        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode("utf-8")

    # ------------------------------------------------------------------
    # KYC status helper
    # ------------------------------------------------------------------

    @classmethod
    def _kyc_status(cls, member) -> dict:
        """Return ``{satisfied: bool, outstanding: list[str]}``.

        Runs the tenant's KYC policy against the member without
        raising. The result drives the "KYC summary" section of the
        statement.
        """
        policy = MemberService.policy_for_tenant(member.tenant_id)
        outstanding: list[str] = []

        if policy.get("nin_required") and not member.nin_enc:
            outstanding.append("NIN")

        if policy.get("photo_required"):
            has_photo = any(d.kind == "photo" and d.deleted_at is None for d in member.documents)
            if not has_photo:
                outstanding.append("Photo")

        if policy.get("next_of_kin_required"):
            has_kin = any(k.deleted_at is None for k in member.next_of_kin)
            if not has_kin:
                outstanding.append("Next of kin")

        if policy.get("beneficiary_required"):
            live = [b for b in member.beneficiaries if b.deleted_at is None]
            if not live:
                outstanding.append("Beneficiary")
            else:
                from app.tenants.members.services.beneficiary_service import (
                    total_shares,
                )

                if total_shares([b.share_percent for b in live]) != 100:
                    outstanding.append("Beneficiary shares (must total 100%)")

        # Belt-and-braces: reuse the validator so the two paths cannot
        # drift.
        try:
            KycService.assert_kyc_satisfied(member, policy)
            satisfied = True
        except KycError:
            satisfied = False

        return {
            "satisfied": satisfied,
            "outstanding": outstanding,
        }

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------

    @staticmethod
    def _tenant(tenant_id: int):
        from app.extensions import db

        return db.session.get(Tenant, int(tenant_id))

    @staticmethod
    def _branch(branch_id: int | None):
        if branch_id is None:
            return None
        from app.extensions import db

        return db.session.get(Branch, int(branch_id))

    @staticmethod
    def _tenant_name(tenant) -> str:
        if tenant is None:
            return current_app.config.get("APP_NAME", "SACCO MIS")
        return tenant.name or tenant.slug
