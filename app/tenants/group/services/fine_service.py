"""FineService — catalog + applied fines + waiver + settlement (OQ-4).

Two tables:
- group_fines_catalog: per-tenant fine schedule (code, name, amount,
  reason_type, active)
- group_fines_applied: per-incident rows referencing a catalog entry,
  with waived / waived_by_user_id / waiver_reason / settled_at

AttendanceService._maybe_apply_fine() calls apply_attendance_fine()
for absent_no_apology and late statuses. absent_with_apology does
not auto-fire. If no active catalog row exists for the status,
apply_attendance_fine() is a silent no-op.

Apply is idempotent per (meeting_id, member_id, catalog_id) — a
re-mark of the same attendance status does not double-fine. Changing
status away from an auto-fine value does NOT reverse an applied fine;
the chair/secretary waives manually via waive().
"""

from datetime import UTC, datetime

from flask import current_app

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..classification import GroupError
from ..models import GroupFineApplied, GroupFineCatalog


class FineService:
    # --- Catalog ---

    @classmethod
    def create_catalog(
        cls,
        *,
        code: str,
        name: str,
        amount,
        reason_type: str,
        user=None,
    ) -> GroupFineCatalog:
        if not code or not code.strip():
            raise GroupError("code_required", "Fine code is required.")
        if not name or not name.strip():
            raise GroupError("name_required", "Fine name is required.")
        if not reason_type or not reason_type.strip():
            raise GroupError("reason_type_required", "reason_type is required.")

        tenant_id = get_tenant_id()

        existing = GroupFineCatalog.query.filter_by(
            tenant_id=tenant_id,
            code=code.strip(),
        ).first()
        if existing is not None:
            raise GroupError(
                "duplicate_code",
                f"Fine code '{code.strip()}' already exists for this tenant.",
            )

        try:
            amt = float(amount)
        except (TypeError, ValueError):
            raise GroupError("invalid_amount", f"Invalid amount: {amount!r}")
        if amt < 0:
            raise GroupError("negative_amount", f"Amount {amt} cannot be negative.")

        cat = GroupFineCatalog(
            tenant_id=tenant_id,
            code=code.strip(),
            name=name.strip(),
            amount=amt,
            reason_type=reason_type.strip(),
            active=True,
        )
        db.session.add(cat)
        db.session.flush()
        return cat

    @classmethod
    def list_catalog(cls, *, active_only: bool = True) -> list[GroupFineCatalog]:
        q = GroupFineCatalog.query.filter_by(tenant_id=get_tenant_id())
        if active_only:
            q = q.filter_by(active=True)
        return q.order_by(GroupFineCatalog.id).all()

    @classmethod
    def deactivate_catalog(cls, catalog: GroupFineCatalog) -> GroupFineCatalog:
        catalog.active = False
        db.session.flush()
        return catalog

    # --- Apply ---

    @classmethod
    def apply(
        cls,
        meeting,
        member,
        *,
        catalog: GroupFineCatalog,
        amount=None,
        user=None,
    ) -> GroupFineApplied:
        if catalog is None:
            raise GroupError("catalog_required", "A catalog entry is required.")

        existing = GroupFineApplied.query.filter_by(
            meeting_id=meeting.id,
            member_id=member.id,
            catalog_id=catalog.id,
        ).first()
        if existing is not None:
            return existing

        if amount is None:
            amt = float(catalog.amount)
        else:
            try:
                amt = float(amount)
            except (TypeError, ValueError):
                raise GroupError("invalid_amount", f"Invalid amount: {amount!r}")
            if amt < 0:
                raise GroupError("negative_amount", f"Amount {amt} cannot be negative.")

        row = GroupFineApplied(
            tenant_id=meeting.tenant_id,
            meeting_id=meeting.id,
            member_id=member.id,
            catalog_id=catalog.id,
            amount=amt,
            waived=False,
        )
        db.session.add(row)
        db.session.flush()

        # Phase 7.4: enqueue the SMS notification in the same transaction
        # as the fine. Lazy import avoids a top-level import cycle
        # (fine_service -> sms_service -> feature_service -> ...).
        # try/except so a missing template or SMS-layer hiccup does not
        # block the fine from being applied - notification is best-effort,
        # domain operation is not.
        try:
            from ...notifications.services.sms_service import SmsService

            applied_at = row.created_at or datetime.now(UTC)
            SmsService.enqueue(
                member=member,
                event_code="fine_applied",
                context={
                    "first_name": member.first_name,
                    "amount": str(row.amount),
                    "date": applied_at.strftime("%Y-%m-%d"),
                    "reason": catalog.name or catalog.reason_type,
                },
                dedupe_key=f"fine_applied:{row.id}",
            )
        except Exception:
            current_app.logger.exception(
                "FineService.apply: SMS enqueue failed for fine %s " "(fine still applied)",
                row.id,
            )

        return row

    @classmethod
    def apply_attendance_fine(
        cls,
        meeting,
        member,
        status: str,
        *,
        user=None,
    ) -> GroupFineApplied | None:
        """Fire the auto-fine for the given attendance status.

        Looks up the earliest-created active catalog row with
        reason_type == status. No active row -> silent no-op.
        Idempotent via apply().
        """
        catalog = (
            GroupFineCatalog.query.filter_by(
                tenant_id=meeting.tenant_id,
                reason_type=status,
                active=True,
            )
            .order_by(GroupFineCatalog.id)
            .first()
        )
        if catalog is None:
            return None
        return cls.apply(meeting, member, catalog=catalog, user=user)

    # --- Waive / settle ---

    @classmethod
    def waive(
        cls,
        fine: GroupFineApplied,
        *,
        user,
        reason: str = "",
    ) -> GroupFineApplied:
        if user is None or getattr(user, "id", None) is None:
            raise GroupError(
                "user_required",
                "Waiving a fine requires an authenticated officer.",
            )
        if not reason or not reason.strip():
            try:
                current_app.logger.warning(
                    "FineService.waive: fine %s waived without a reason",
                    fine.id,
                )
            except Exception:
                pass
        fine.waived = True
        fine.waived_by_user_id = user.id
        fine.waiver_reason = (reason or "").strip() or None
        db.session.flush()
        return fine

    @classmethod
    def settle(cls, fine: GroupFineApplied) -> GroupFineApplied:
        if fine.waived:
            raise GroupError(
                "fine_already_waived",
                "Cannot settle a waived fine.",
            )
        if fine.settled_at is not None:
            raise GroupError(
                "already_settled",
                f"Fine {fine.id} is already settled.",
            )
        fine.settled_at = datetime.now(UTC).replace(tzinfo=None)
        db.session.flush()
        return fine

    # --- Queries ---

    @classmethod
    def list_applied(
        cls,
        *,
        meeting_id=None,
        member_id=None,
        unpaid_only: bool = False,
    ) -> list[GroupFineApplied]:
        q = GroupFineApplied.query.filter_by(tenant_id=get_tenant_id())
        if meeting_id is not None:
            q = q.filter_by(meeting_id=meeting_id)
        if member_id is not None:
            q = q.filter_by(member_id=member_id)
        if unpaid_only:
            q = q.filter_by(waived=False, settled_at=None)
        return q.order_by(GroupFineApplied.id).all()
