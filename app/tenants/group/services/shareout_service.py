"""ShareoutService — D6 pool computation + per-member pro-rata payouts.

State machine (ADR-0047 §State machines):

    draft ──review──▶ reviewed ──approve──▶ approved ──distribute──▶ distributed ──close──▶ closed
                                                │
                                                └──revert──▶ draft   (only if no payout recorded)

Formula (D6):

    total_pool = cash_at_shareout + Σ(outstanding_loans_principal+interest)
               − Σ(unpaid_fines) − Σ(expenses)

    member_payout = (member_savings / total_savings) × total_pool
    net_payout    = member_payout − outstanding_loan_offset

`expenses` is 0 in Phase 6 (no expense table). Unpaid fines are
`waived=False AND settled_at IS NULL` on group_fines_applied. If the
group settles all fines before share-out and has no outstanding
loans, then `Σnet_payout == cash_at_shareout` (the exit criterion).
Otherwise the difference is absorbed by the pool-level adjustments.

Fund rollforwards (social + welfare) are computed at close() and
written as group_fund_transactions rows with kind='rollforward'.
"""

from datetime import UTC, datetime
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from flask import current_app

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..classification import GroupError, ShareoutStatus
from ..models import (
    GroupFineApplied,
    GroupFundTransaction,
    GroupLoan,
    GroupMeeting,
    GroupMeetingEntry,
    GroupShareoutPayout,
    GroupShareoutRun,
)

_TWO = Decimal("0.01")


def _money(x) -> Decimal:
    return Decimal(x or 0).quantize(_TWO, rounding=ROUND_HALF_UP)


class ShareoutService:
    # --- Pool computation ---

    @classmethod
    def _compute_cash_at_shareout(cls, cycle) -> Decimal:
        last = (
            db.session.query(GroupMeeting)
            .filter(
                GroupMeeting.cycle_id == cycle.id,
                GroupMeeting.status == "closed",
            )
            .order_by(GroupMeeting.meeting_number.desc())
            .first()
        )
        if last is None:
            raise GroupError(
                "no_closed_meetings",
                "The cycle has no closed meetings; cash cannot be determined.",
            )
        return _money(last.cash_closing_physical or 0)

    @classmethod
    def _compute_outstanding_loans(cls, cycle) -> Decimal:
        total = (
            db.session.query(
                db.func.coalesce(
                    db.func.sum(GroupLoan.balance_principal + GroupLoan.balance_interest),
                    0,
                )
            )
            .filter(
                GroupLoan.cycle_id == cycle.id,
                GroupLoan.status == "active",
            )
            .scalar()
        )
        return _money(total)

    @classmethod
    def _compute_unpaid_fines(cls, cycle) -> Decimal:
        # Fines applied to this cycle's meetings that are neither waived
        # nor settled. meeting_id IN (cycle's meetings).
        total = (
            db.session.query(db.func.coalesce(db.func.sum(GroupFineApplied.amount), 0))
            .join(GroupMeeting, GroupMeeting.id == GroupFineApplied.meeting_id)
            .filter(
                GroupMeeting.cycle_id == cycle.id,
                GroupFineApplied.waived.is_(False),
                GroupFineApplied.settled_at.is_(None),
            )
            .scalar()
        )
        return _money(total)

    @classmethod
    def _compute_total_savings(cls, cycle) -> dict[int, Decimal]:
        rows = (
            db.session.query(
                GroupMeetingEntry.member_id,
                db.func.coalesce(db.func.sum(GroupMeetingEntry.savings_amount), 0).label("savings"),
            )
            .join(GroupMeeting, GroupMeeting.id == GroupMeetingEntry.meeting_id)
            .filter(GroupMeeting.cycle_id == cycle.id)
            .group_by(GroupMeetingEntry.member_id)
            .all()
        )
        return {mid: _money(s) for mid, s in rows if _money(s) > 0}

    @classmethod
    def _member_loan_offsets(cls, cycle) -> dict[int, Decimal]:
        rows = (
            db.session.query(
                GroupLoan.member_id,
                db.func.coalesce(
                    db.func.sum(GroupLoan.balance_principal + GroupLoan.balance_interest),
                    0,
                ).label("offset"),
            )
            .filter(
                GroupLoan.cycle_id == cycle.id,
                GroupLoan.status == "active",
            )
            .group_by(GroupLoan.member_id)
            .all()
        )
        return {mid: _money(o) for mid, o in rows if _money(o) > 0}

    @classmethod
    def _fund_balances(cls, cycle) -> tuple[Decimal, Decimal]:
        """Return (social_balance, welfare_balance) at cycle end.

        balance(fund) = Σ contribution − Σ disbursement − Σ refund
        (rollforward rows are the outputs, not inputs).
        """

        def _one(fund_name: str) -> Decimal:
            contrib = (
                db.session.query(db.func.coalesce(db.func.sum(GroupFundTransaction.amount), 0))
                .filter(
                    GroupFundTransaction.cycle_id == cycle.id,
                    GroupFundTransaction.fund == fund_name,
                    GroupFundTransaction.kind == "contribution",
                )
                .scalar()
            )
            out = (
                db.session.query(db.func.coalesce(db.func.sum(GroupFundTransaction.amount), 0))
                .filter(
                    GroupFundTransaction.cycle_id == cycle.id,
                    GroupFundTransaction.fund == fund_name,
                    GroupFundTransaction.kind.in_(("disbursement", "refund")),
                )
                .scalar()
            )
            return _money(_money(contrib) - _money(out))

        return _one("social"), _one("welfare")

    # --- Lifecycle ---

    @classmethod
    def create_run(cls, cycle, *, notes: str | None = None, user=None) -> GroupShareoutRun:
        if cycle.status != "closing":
            raise GroupError(
                "invalid_status",
                f"Cannot create shareout run from cycle status "
                f"'{cycle.status}' (must be 'closing').",
            )
        existing = GroupShareoutRun.query.filter_by(cycle_id=cycle.id).first()
        if existing is not None:
            raise GroupError(
                "run_exists",
                f"Shareout run already exists for cycle {cycle.id} "
                f"(status '{existing.status}').",
            )

        cash = cls._compute_cash_at_shareout(cycle)
        loans = cls._compute_outstanding_loans(cycle)
        fines = cls._compute_unpaid_fines(cycle)
        # expenses = 0 in Phase 6
        interest_total = _money(
            db.session.query(
                db.func.coalesce(
                    db.func.sum(GroupLoan.balance_interest),
                    0,
                )
            )
            .filter(
                GroupLoan.cycle_id == cycle.id,
                GroupLoan.status == "active",
            )
            .scalar()
        )

        total_pool = cash + loans - fines
        if total_pool < 0:
            total_pool = Decimal("0.00")

        savings_by_member = cls._compute_total_savings(cycle)
        total_savings = sum(savings_by_member.values(), Decimal("0"))
        if total_savings <= 0:
            raise GroupError(
                "no_savings",
                "The cycle has no savings contributions; shareout cannot run.",
            )

        offsets = cls._member_loan_offsets(cycle)
        social_rf, welfare_rf = cls._fund_balances(cycle)

        run = GroupShareoutRun(
            tenant_id=get_tenant_id(),
            cycle_id=cycle.id,
            status=ShareoutStatus.DRAFT.value,
            total_pool=total_pool,
            interest_pool=interest_total,
            social_fund_rollforward=social_rf,
            welfare_fund_rollforward=welfare_rf,
            notes=notes,
        )
        db.session.add(run)
        db.session.flush()

        # Hamilton largest-remainder allocation (D6 conservation).
        # Pure pro-rata + per-member round-to-2 leaves up to (N-1) cents
        # of the pool undistributed; Hamilton's method distributes those
        # leftover cents to the members with the largest fractional
        # remainders, guaranteeing sum(payout_amount) == total_pool.
        floored: dict[int, Decimal] = {}
        remainders: dict[int, Decimal] = {}
        for mid, member_savings in savings_by_member.items():
            exact = (member_savings / total_savings) * total_pool
            f = exact.quantize(_TWO, rounding=ROUND_DOWN)
            floored[mid] = f
            remainders[mid] = exact - f

        shortfall = _money(total_pool - sum(floored.values(), Decimal("0")))
        shortfall_cents = int((shortfall / _TWO).to_integral_value()) if shortfall > 0 else 0

        # Stable tiebreak by member_id so runs are reproducible.
        priority = sorted(remainders, key=lambda m: (-remainders[m], m))
        for i in range(min(shortfall_cents, len(priority))):
            floored[priority[i]] = floored[priority[i]] + _TWO

        # Conservation check (defensive; must always hold)
        distributed = sum(floored.values(), Decimal("0"))
        if distributed != _money(total_pool):
            raise GroupError(
                "allocation_mismatch",
                f"Hamilton allocation produced {distributed}, " f"expected {total_pool}.",
            )

        payouts_created: list[GroupShareoutPayout] = []
        for member_id, member_savings in savings_by_member.items():
            payout = floored[member_id]
            offset = offsets.get(member_id, Decimal("0.00"))
            net = _money(payout - offset)
            payout_row = GroupShareoutPayout(
                tenant_id=run.tenant_id,
                shareout_run_id=run.id,
                member_id=member_id,
                shares_held=member_savings,
                payout_amount=payout,
                outstanding_loan_offset=offset,
                net_payout=net,
            )
            db.session.add(payout_row)
            payouts_created.append(payout_row)

        db.session.flush()

        # Phase 7.4b: one shareout_computed SMS per member. Lazy import,
        # best-effort try/except (missing template must not block the
        # shareout). Notification fires at run-creation (per ADR-0049
        # "compute time"), so members learn their payout before the
        # distribution meeting.
        try:
            from ....platform.tenants.models import Tenant
            from ...members.models import Member
            from ...notifications.services.sms_service import SmsService

            tenant = db.session.get(Tenant, run.tenant_id)
            group_name = tenant.name if tenant else ""

            for pr in payouts_created:
                m = db.session.get(Member, pr.member_id)
                if m is None:
                    continue
                SmsService.enqueue(
                    member=m,
                    event_code="shareout_computed",
                    context={
                        "first_name": m.first_name,
                        "group_name": group_name,
                        "payout": str(pr.net_payout),
                    },
                    dedupe_key=f"shareout_computed:{pr.id}",
                )
        except Exception:
            current_app.logger.exception(
                "ShareoutService.create_run: SMS enqueue failed " "(shareout still computed)",
            )

        return run

    @classmethod
    def review(cls, run: GroupShareoutRun, *, user=None) -> GroupShareoutRun:
        if run.status != ShareoutStatus.DRAFT.value:
            raise GroupError(
                "invalid_status",
                f"Cannot review from status '{run.status}' (must be 'draft').",
            )
        run.status = ShareoutStatus.REVIEWED.value
        db.session.flush()
        return run

    @classmethod
    def approve(cls, run: GroupShareoutRun, *, user) -> GroupShareoutRun:
        if run.status != ShareoutStatus.REVIEWED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot approve from status '{run.status}' (must be 'reviewed').",
            )
        if user is None or getattr(user, "id", None) is None:
            raise GroupError(
                "user_required", "Shareout approval requires an authenticated officer."
            )
        run.status = ShareoutStatus.APPROVED.value
        run.approved_at = datetime.now(UTC).replace(tzinfo=None)
        run.approved_by_user_id = user.id
        db.session.flush()
        return run

    @classmethod
    def distribute(cls, run: GroupShareoutRun, *, user) -> GroupShareoutRun:
        if run.status != ShareoutStatus.APPROVED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot distribute from status '{run.status}' " f"(must be 'approved').",
            )
        if user is None or getattr(user, "id", None) is None:
            raise GroupError(
                "user_required",
                "Shareout distribution requires an authenticated officer.",
            )
        run.status = ShareoutStatus.DISTRIBUTED.value
        run.distributed_at = datetime.now(UTC).replace(tzinfo=None)
        run.distributed_by_user_id = user.id
        db.session.flush()
        return run

    @classmethod
    def revert_to_draft(cls, run: GroupShareoutRun, *, user=None) -> GroupShareoutRun:
        if run.status != ShareoutStatus.APPROVED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot revert from status '{run.status}' (must be 'approved').",
            )
        already_paid = (
            db.session.query(db.func.count(GroupShareoutPayout.id))
            .filter(
                GroupShareoutPayout.shareout_run_id == run.id,
                GroupShareoutPayout.paid_at.isnot(None),
            )
            .scalar()
        )
        if already_paid:
            raise GroupError(
                "payouts_recorded",
                f"{already_paid} payout(s) already paid; cannot revert.",
            )
        run.status = ShareoutStatus.DRAFT.value
        run.approved_at = None
        run.approved_by_user_id = None
        db.session.flush()
        return run

    @classmethod
    def close(cls, run: GroupShareoutRun, *, user=None) -> GroupShareoutRun:
        if run.status != ShareoutStatus.DISTRIBUTED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot close from status '{run.status}' " f"(must be 'distributed').",
            )
        unpaid = (
            db.session.query(db.func.count(GroupShareoutPayout.id))
            .filter(
                GroupShareoutPayout.shareout_run_id == run.id,
                GroupShareoutPayout.paid_at.is_(None),
            )
            .scalar()
        )
        if unpaid:
            raise GroupError(
                "payouts_unpaid",
                f"{unpaid} payout(s) not yet marked paid; cannot close.",
            )

        # Rollforward fund transactions (D6): carry each fund balance
        # into the next cycle as kind='rollforward'. cycle_id set on
        # these rows makes them visible to the next cycle's queries if
        # we ever add a "rollforward destination" linkage; for Phase 6
        # they are simply a ledger row attached to this cycle.
        now = datetime.now(UTC).replace(tzinfo=None)
        if run.social_fund_rollforward and run.social_fund_rollforward > 0:
            db.session.add(
                GroupFundTransaction(
                    tenant_id=run.tenant_id,
                    cycle_id=run.cycle_id,
                    fund="social",
                    kind="rollforward",
                    amount=run.social_fund_rollforward,
                    reason="Shareout rollforward",
                    posted_at=now,
                    posted_by_user_id=getattr(user, "id", None) if user else None,
                )
            )
        if run.welfare_fund_rollforward and run.welfare_fund_rollforward > 0:
            db.session.add(
                GroupFundTransaction(
                    tenant_id=run.tenant_id,
                    cycle_id=run.cycle_id,
                    fund="welfare",
                    kind="rollforward",
                    amount=run.welfare_fund_rollforward,
                    reason="Shareout rollforward",
                    posted_at=now,
                    posted_by_user_id=getattr(user, "id", None) if user else None,
                )
            )

        run.status = ShareoutStatus.CLOSED.value
        db.session.flush()
        return run
