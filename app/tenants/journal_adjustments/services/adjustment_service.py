"""Maker-checker journal adjustments (Phase 5 Part 3, ADR-0043).

Lifecycle:

    prepare()  -> draft
    submit()   -> pending_approval
    approve()  -> posted (creates a JournalEntry via GLService.post)
    reject()   -> rejected (from pending_approval)
    void()     -> voided (from posted; reverses the JournalEntry)

Rules enforced here, not in the schema:

  * The state machine — transitions are declared in
    `classification.ALLOWED_TRANSITIONS`. `draft -> posted` directly
    is illegal; approval requires a pending state first.
  * Self-approval — `approve()` refuses when the approver is the
    preparer. Same user may prepare and approve a DIFFERENT
    adjustment; the invariant is per-row.
  * Line invariants — every line has exactly one non-zero side,
    sum(debit) == sum(credit), sum(debit) > 0. Validated at prepare
    time (fail fast, no half-stage) and re-validated at approve time
    (defensive — nothing should have drifted, but a corrupted JSONB
    should not silently post to the GL).
  * Reference uniqueness — per tenant. Race-safe at the DB unique
    constraint; the service check is a readable error, not the
    guarantee.

All methods raise `JournalAdjustmentError(code)` on failure. None of
them commit — same convention as every other service in the codebase.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from app.extensions import db
from app.tenants.accounting.models import JournalEntry
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.accounting.services.period_close_service import (
    PeriodCloseService,
)
from app.tenants.journal_adjustments.classification import (
    ALLOWED_TRANSITIONS,
    JournalAdjustmentError,
)
from app.tenants.journal_adjustments.models import JournalAdjustment

# ---------------------------------------------------------------------------
# Line parsing and validation
# ---------------------------------------------------------------------------


def _parse_lines(raw_lines) -> list[dict[str, str]]:
    """Accept both a JSONB list-of-dicts (from the DB) and a raw
    textarea string (from the form), return the canonical
    list-of-dicts form with decimal strings.
    """
    if isinstance(raw_lines, str):
        lines: list[dict[str, str]] = []
        for i, raw in enumerate(raw_lines.strip().splitlines(), start=1):
            parts = [p.strip() for p in raw.split(",")]
            if len(parts) != 3:
                raise JournalAdjustmentError(
                    "malformed_lines",
                    f"line {i}: expected 'code,debit,credit', got {raw!r}",
                )
            code, debit_s, credit_s = parts
            if not code:
                raise JournalAdjustmentError("malformed_lines", f"line {i}: empty code")
            try:
                debit = Decimal(debit_s or "0")
                credit = Decimal(credit_s or "0")
            except InvalidOperation as exc:
                raise JournalAdjustmentError(
                    "malformed_lines",
                    f"line {i}: could not parse amount {debit_s!r}/{credit_s!r}",
                ) from exc
            lines.append({"code": code, "debit": str(debit), "credit": str(credit)})
        return lines

    if isinstance(raw_lines, list):
        return [
            {
                "code": str(row.get("code", "")),
                "debit": str(row.get("debit", "0")),
                "credit": str(row.get("credit", "0")),
            }
            for row in raw_lines
        ]

    raise JournalAdjustmentError(
        "malformed_lines",
        f"expected str or list, got {type(raw_lines).__name__}",
    )


def _validate_lines(lines: list[dict[str, str]]) -> tuple[Decimal, Decimal]:
    """Return (total_debit, total_credit), raising on any invariant."""
    if not lines:
        raise JournalAdjustmentError("empty_lines")

    total_debit = Decimal("0")
    total_credit = Decimal("0")

    for i, row in enumerate(lines, start=1):
        if "code" not in row or "debit" not in row or "credit" not in row:
            raise JournalAdjustmentError(
                "malformed_lines",
                f"line {i}: missing one of code/debit/credit",
            )
        if not row["code"]:
            raise JournalAdjustmentError("malformed_lines", f"line {i}: empty code")
        try:
            debit = Decimal(row["debit"])
            credit = Decimal(row["credit"])
        except InvalidOperation as exc:
            raise JournalAdjustmentError(
                "malformed_lines", f"line {i}: could not parse amounts"
            ) from exc

        if debit < 0 or credit < 0:
            raise JournalAdjustmentError(
                "malformed_lines",
                f"line {i}: amounts must be non-negative " f"(debit={debit}, credit={credit})",
            )
        if debit > 0 and credit > 0:
            raise JournalAdjustmentError(
                "malformed_lines",
                f"line {i}: exactly one of debit/credit must be zero "
                f"(debit={debit}, credit={credit})",
            )
        if debit == 0 and credit == 0:
            raise JournalAdjustmentError(
                "malformed_lines",
                f"line {i}: debit and credit are both zero",
            )

        total_debit += debit
        total_credit += credit

    if total_debit != total_credit:
        raise JournalAdjustmentError("unbalanced", f"DR {total_debit} != CR {total_credit}")
    if total_debit == 0:
        raise JournalAdjustmentError("zero_total")

    return total_debit, total_credit


def _require_transition(adjustment: JournalAdjustment, target: str) -> None:
    allowed = ALLOWED_TRANSITIONS.get(adjustment.status, frozenset())
    if target not in allowed:
        raise JournalAdjustmentError(
            "invalid_transition",
            f"cannot move #{adjustment.id} from " f"{adjustment.status!r} to {target!r}",
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _adjustment_posting_date(adj: JournalAdjustment) -> date:
    """Last day of the adjustment's accounting period.

    Same derivation used by ``approve()`` when posting to the GL. Kept
    as a small helper so ``submit()`` and ``approve()`` compute the
    posting date identically, and so a future change (e.g. a
    per-adjustment posting date) lands in one place.
    """
    last_day = calendar.monthrange(adj.period_year, adj.period_month)[1]
    return date(adj.period_year, adj.period_month, last_day)


def _assert_period_open(adj: JournalAdjustment, tenant_id: int) -> None:
    """Refuse if the adjustment's posting date is inside a closed period.

    Called from ``submit()`` (early UX feedback) and ``approve()``
    (the load-bearing guard - that's where GL is touched). Raises
    ``JournalAdjustmentError("period_locked", ...)`` per ADR-0044 §D8
    as amended by that ADR's implementation (the text says
    ``post()``; the shipped method is ``approve()``).
    """
    posting_date = _adjustment_posting_date(adj)
    if PeriodCloseService.is_locked(tenant_id, posting_date):
        raise JournalAdjustmentError(
            "period_locked",
            f"posting date {posting_date} is inside a closed accounting period",
        )


def prepare(
    tenant_id: int,
    *,
    reference: str,
    description: str,
    reason: str,
    period_year: int,
    period_month: int,
    lines,
    actor_id: int | None,
) -> JournalAdjustment:
    """Create a draft adjustment. Does not commit."""
    ref = (reference or "").strip()
    if not ref:
        raise JournalAdjustmentError("malformed_lines", "reference is empty")

    existing = (
        db.session.query(JournalAdjustment.id).filter_by(tenant_id=tenant_id, reference=ref).first()
    )
    if existing is not None:
        raise JournalAdjustmentError(
            "reference_exists",
            f"reference {ref!r} already used by id={existing[0]}",
        )

    canonical = _parse_lines(lines)
    total_debit, total_credit = _validate_lines(canonical)

    adj = JournalAdjustment(
        tenant_id=tenant_id,
        reference=ref,
        description=(description or "").strip(),
        reason=(reason or "").strip(),
        period_year=int(period_year),
        period_month=int(period_month),
        total_debit=total_debit,
        total_credit=total_credit,
        lines=canonical,
        status="draft",
        prepared_by_user_id=actor_id,
        prepared_at=datetime.now(UTC),
    )
    db.session.add(adj)
    return adj


def submit(
    tenant_id: int,
    adjustment_id: int,
    *,
    actor_id: int | None = None,
) -> JournalAdjustment:
    """draft -> pending_approval. Does not commit."""
    adj = db.session.get(JournalAdjustment, adjustment_id)
    if adj is None or adj.tenant_id != tenant_id:
        raise JournalAdjustmentError("not_found", f"adjustment id={adjustment_id}")

    _require_transition(adj, "pending_approval")
    _assert_period_open(adj, tenant_id)
    adj.status = "pending_approval"
    return adj


def approve(
    tenant_id: int,
    adjustment_id: int,
    *,
    actor_id: int,
) -> JournalAdjustment:
    """pending_approval -> posted. Posts the entry to the GL.

    Refuses self-approval. Re-validates lines defensively before
    calling GLService.post(). Does not commit.
    """
    adj = db.session.get(JournalAdjustment, adjustment_id)
    if adj is None or adj.tenant_id != tenant_id:
        raise JournalAdjustmentError("not_found", f"adjustment id={adjustment_id}")

    _require_transition(adj, "posted")

    if actor_id is not None and actor_id == adj.prepared_by_user_id:
        raise JournalAdjustmentError(
            "self_approval",
            f"user {actor_id} cannot approve their own adjustment #{adj.id}",
        )

    _assert_period_open(adj, tenant_id)

    lines = _parse_lines(adj.lines)
    _validate_lines(lines)

    last_day = calendar.monthrange(adj.period_year, adj.period_month)[1]
    posting_date = date(adj.period_year, adj.period_month, last_day)

    entry = GLService.post(
        source_kind="journal.adjustment",
        source_id=adj.id,
        posting_date=posting_date,
        lines=lines,
        tenant_id=tenant_id,
        created_by_user_id=actor_id,
    )

    adj.status = "posted"
    adj.approved_by_user_id = actor_id
    adj.approved_at = datetime.now(UTC)
    adj.journal_entry_id = entry.id
    return adj


def reject(
    tenant_id: int,
    adjustment_id: int,
    *,
    actor_id: int | None = None,
    reason: str = "",
) -> JournalAdjustment:
    """pending_approval -> rejected. Does not commit."""
    adj = db.session.get(JournalAdjustment, adjustment_id)
    if adj is None or adj.tenant_id != tenant_id:
        raise JournalAdjustmentError("not_found", f"adjustment id={adjustment_id}")

    _require_transition(adj, "rejected")

    if actor_id is not None and actor_id == adj.prepared_by_user_id:
        raise JournalAdjustmentError(
            "self_approval",
            f"user {actor_id} cannot reject their own adjustment #{adj.id}",
        )

    text_reason = (reason or "").strip()
    if not text_reason:
        raise JournalAdjustmentError("malformed_lines", "rejection reason is empty")

    adj.status = "rejected"
    adj.rejection_reason = text_reason
    return adj


def void(
    tenant_id: int,
    adjustment_id: int,
    *,
    actor_id: int | None = None,
    reason: str = "",
) -> JournalAdjustment:
    """posted -> voided. Reverses the linked JournalEntry. Does not commit."""
    adj = db.session.get(JournalAdjustment, adjustment_id)
    if adj is None or adj.tenant_id != tenant_id:
        raise JournalAdjustmentError("not_found", f"adjustment id={adjustment_id}")

    _require_transition(adj, "voided")

    if not adj.journal_entry_id:
        raise JournalAdjustmentError(
            "no_journal_entry",
            f"adjustment #{adj.id} is 'posted' but has no journal_entry_id",
        )

    text_reason = (reason or "").strip()
    if not text_reason:
        raise JournalAdjustmentError("malformed_lines", "void reason is empty")

    entry = db.session.get(JournalEntry, adj.journal_entry_id)
    if entry is None or entry.tenant_id != tenant_id:
        raise JournalAdjustmentError(
            "no_journal_entry",
            f"journal entry id={adj.journal_entry_id} missing or wrong tenant",
        )

    # Reversal posts as of the original entry's posting_date, so a
    # voided adjustment nets to zero in the same accounting period.
    # This matches what "voided" means — the adjustment is treated as
    # though it never happened, not as a correction in a later period.
    #
    # When period-close enforcement lands (ADR-0044, Phase 5 Part 4),
    # voiding a posted adjustment in a closed period will need a guard
    # here that redirects to a journal-adjustment-in-current-period
    # instead. That guard does not exist yet because no period close
    # exists yet.
    GLService.reverse(
        entry,
        posting_date=entry.posting_date,
        reason=text_reason,
        actor_id=actor_id,
    )

    adj.status = "voided"
    return adj
