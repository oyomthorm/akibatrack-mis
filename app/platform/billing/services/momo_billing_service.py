"""MoMo billing (Phase 1 Part 2: stub).

Real MTN MoMo Collections integration arrives in Phase 7.
"""

import uuid
from datetime import UTC, datetime

from ....extensions import db
from ..models import Payment


class MomoBillingService:
    PROVIDER = "mtn_momo_stub"

    @staticmethod
    def initiate_payment(invoice, msisdn: str) -> dict:
        """
        Record a pending Payment and return the provider payload the caller
        should POST (or simulate) against MTN.
        """
        ref = f"STUB-{uuid.uuid4().hex[:12].upper()}"
        payment = Payment(
            tenant_id=invoice.tenant_id,
            invoice_id=invoice.id,
            amount=invoice.balance or invoice.total or 0,
            method="momo",
            provider_ref=ref,
            notes=f"MoMo stub initiate -> {msisdn}",
        )
        db.session.add(payment)
        db.session.commit()
        return {
            "provider": MomoBillingService.PROVIDER,
            "reference": ref,
            "msisdn": msisdn,
            "amount": str(payment.amount),
            "currency": invoice.currency,
            "status": "pending",
        }

    @staticmethod
    def handle_callback(payload: dict) -> bool:
        """
        Idempotent callback handler for the stub.
        Expected payload: {"reference": "...", "status": "SUCCESSFUL"|"FAILED", ...}
        Returns True if the invoice ended up paid.
        """
        ref = payload.get("reference")
        status = (payload.get("status") or "").upper()
        if not ref:
            return False

        payment = Payment.query.filter_by(provider_ref=ref).first()
        if not payment:
            return False

        # Idempotent: already paid
        if payment.invoice.status == "paid":
            return True

        if status in ("SUCCESSFUL", "SUCCESS", "PAID"):
            payment.paid_at = datetime.now(UTC)
            payment.notes = (payment.notes or "") + " | callback: success"
            if (payment.invoice.amount_paid or 0) >= (payment.invoice.total or 0):
                payment.invoice.status = "paid"
            db.session.commit()
            return True

        # failed / cancelled
        payment.notes = (payment.notes or "") + f" | callback: {status or 'FAILED'}"
        db.session.commit()
        return False
