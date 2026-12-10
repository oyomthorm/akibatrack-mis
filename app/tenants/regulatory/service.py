"""Service layer for regulatory returns (ADR-0046, Phase 9 Part 1a).

Conventions match PeriodCloseService: classmethods, db.session.flush()
(not commit), domain errors as exception classes with a ``code``.

Two service methods work the same row in different ways:

  regenerate          - replaces the body. Draft mutates in place; any
                        other status supersedes (new row, old row's
                        superseded_by_return_id set). Does NOT clear
                        is_stale - per ADR amendment A3, only
                        repoint_period_close() clears the flag.

  repoint_period_close- draft only. Sets period_close_id and clears
                        is_stale. The only in-place mutation that clears
                        the flag (A3 rule 4).

Typical flow for a stale draft:
  repoint_period_close(new_close_id) -> regenerate(new_body) -> mark_ready_for_review(new_close_id)
"""

from datetime import UTC, datetime

from app.extensions import db
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.regulatory import approval, transitions
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnSubmission,
)


class RegulatoryError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _utcnow():
    return datetime.now(UTC)


class ReturnService:
    @classmethod
    def create_draft(
        cls,
        *,
        tenant_id,
        definition_id,
        period_start,
        period_end,
        created_by=None,
        body=None,
    ):
        if period_end < period_start:
            raise RegulatoryError("date_order", "period_end must be >= period_start")
        definition = db.session.get(ReturnDefinition, definition_id)
        if definition is None:
            raise RegulatoryError("definition_not_found", f"definition {definition_id} not found")
        if not definition.active:
            raise RegulatoryError("definition_inactive", f"definition {definition_id} is inactive")
        existing = Return.query.filter(
            Return.tenant_id == tenant_id,
            Return.definition_id == definition_id,
            Return.period_start == period_start,
            Return.period_end == period_end,
            Return.superseded_by_return_id.is_(None),
        ).first()
        if existing is not None:
            raise RegulatoryError(
                "current_revision_exists",
                f"a non-superseded return already exists for this period (id={existing.id})",
            )
        r = Return(
            tenant_id=tenant_id,
            definition_id=definition_id,
            period_start=period_start,
            period_end=period_end,
            status="draft",
            body=dict(body) if body else {},
            revision=1,
            is_stale=False,
            created_by=created_by,
        )
        db.session.add(r)
        db.session.flush()
        return r

    @classmethod
    def regenerate(cls, return_, *, body, actor_id=None):
        if return_.status == "draft":
            if transitions.is_frozen(return_):
                raise RegulatoryError(
                    "frozen",
                    f"Return {return_.id} body is frozen; regenerate from a non-draft state",
                )
            return_.body = dict(body)
            db.session.flush()
            return return_

        if return_.superseded_by_return_id is not None:
            raise RegulatoryError(
                "already_superseded",
                f"Return {return_.id} is already superseded by {return_.superseded_by_return_id}",
            )
        # Leave the partial unique index (WHERE superseded_by_return_id
        # IS NULL) before inserting the replacement row. A self-reference
        # is a valid FK and is excluded by the index predicate, so the
        # INSERT of new_r (superseded_by_return_id=NULL) does not collide
        # with the old row still being current for the same
        # (tenant, definition, period). See migration 0053
        # ux_returns_current_revision.
        return_.superseded_by_return_id = return_.id
        db.session.flush()
        new_r = Return(
            tenant_id=return_.tenant_id,
            definition_id=return_.definition_id,
            period_start=return_.period_start,
            period_end=return_.period_end,
            period_close_id=return_.period_close_id,
            status="draft",
            body=dict(body),
            revision=return_.revision + 1,
            is_stale=False,
            supersedes_return_id=return_.id,
            created_by=actor_id,
            generated_by=actor_id,
            generated_at=_utcnow(),
        )
        db.session.add(new_r)
        db.session.flush()
        return_.superseded_by_return_id = new_r.id
        db.session.flush()
        return new_r

    @classmethod
    def repoint_period_close(cls, return_, *, period_close_id, actor_id=None):
        if return_.status != "draft":
            raise RegulatoryError(
                "not_draft",
                f"repoint_period_close requires status 'draft' (got {return_.status!r})",
            )
        if period_close_id is None:
            raise RegulatoryError("missing_period_close", "period_close_id is required")
        period = db.session.get(AccountingPeriod, period_close_id)
        if period is None:
            raise RegulatoryError(
                "period_close_not_found",
                f"accounting_period {period_close_id} not found",
            )
        if period.status != "closed":
            raise RegulatoryError(
                "period_close_not_closed",
                f"accounting_period {period_close_id} is not closed",
            )
        return_.period_close_id = period_close_id
        return_.is_stale = False
        db.session.flush()

    @classmethod
    def mark_ready_for_review(cls, return_, *, period_close_id, actor_id=None):
        if return_.is_stale:
            raise RegulatoryError(
                "stale_regenerate",
                f"Return {return_.id} is stale; call repoint_period_close or regenerate",
            )
        transitions.assert_transition(return_, "ready_for_review")
        if not return_.body:
            raise RegulatoryError("empty_body", "cannot mark ready for review with empty body")
        if period_close_id is None:
            raise RegulatoryError("missing_period_close", "period_close_id is required")
        period = db.session.get(AccountingPeriod, period_close_id)
        if period is None:
            raise RegulatoryError(
                "period_close_not_found",
                f"accounting_period {period_close_id} not found",
            )
        if period.status != "closed":
            raise RegulatoryError(
                "period_close_not_closed",
                f"accounting_period {period_close_id} is not closed",
            )
        return_.period_close_id = period_close_id
        return_.status = "ready_for_review"
        db.session.flush()

    @classmethod
    def approve(cls, return_, *, approver):
        transitions.assert_transition(return_, "approved")
        approval.require_approval_permission(approver)
        return_.approved_by = approver.id
        return_.approved_at = _utcnow()
        return_.status = "approved"
        db.session.flush()

    @classmethod
    def submit(cls, return_, *, submitter, submitted_at=None):
        transitions.assert_transition(return_, "submitted")
        approval.require_distinct_approver(return_=return_, submitter_id=submitter.id)
        sub = ReturnSubmission(
            tenant_id=return_.tenant_id,
            return_id=return_.id,
            submitted_at=submitted_at or _utcnow(),
            submitted_by=submitter.id,
            approved_by=return_.approved_by,
            revision_at_submission=return_.revision,
        )
        db.session.add(sub)
        return_.status = "submitted"
        db.session.flush()
        return sub

    @classmethod
    def acknowledge(cls, return_, *, ack_ref, actor_id=None, acknowledged_at=None):
        transitions.assert_transition(return_, "acknowledged")
        sub = transitions.latest_submission(return_)
        if sub is None:
            raise RegulatoryError("no_submission", "no submission to acknowledge")
        sub.acknowledgement_ref = ack_ref
        sub.acknowledged_at = acknowledged_at or _utcnow()
        return_.status = "acknowledged"
        db.session.flush()

    @classmethod
    def reject(cls, return_, *, reason, actor_id=None, rejected_at=None):
        if not reason or not reason.strip():
            raise RegulatoryError("missing_reason", "rejection reason is required")
        transitions.assert_reject_reopen(return_)
        sub = transitions.latest_submission(return_)
        sub.rejection_reason = reason.strip()
        sub.rejected_at = rejected_at or _utcnow()
        return_.status = "draft"
        db.session.flush()

    @classmethod
    def mark_stale(cls, period_close_id):
        """Mark every Return referencing ``period_close_id`` as stale (A3).

        Returns the count of rows updated. Called from
        PeriodCloseService.reopen() - the hook lands in a later commit.
        """
        if period_close_id is None:
            return 0
        count = Return.query.filter(Return.period_close_id == period_close_id).update(
            {"is_stale": True}, synchronize_session=False
        )
        db.session.flush()
        return count
