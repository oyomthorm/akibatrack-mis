"""Transaction-category anomaly rules (ADR-0052 D8).

Four rules, all reading from savings_transactions. Each takes
AlertContext and returns an AlertDraft or None.

  Rule 1 (event) tx.structuring_threshold
    Three or more transactions by the same member within 24h, each
    in the band [80%, 100%) of the maker-checker threshold. Classic
    structuring pattern.

  Rule 2 (batch) tx.rapid_succession
    Five or more transactions by the same member within any 60s
    window in the last 24h.

  Rule 3 (batch) tx.outlier_baseline
    A 24h transaction > 5x the member's 90-day median. Skips members
    with fewer than 5 historical samples.

  Rule 4 (batch) tx.round_amount_burst
    Three or more round-amount (multiple of 100,000 UGX) transactions
    on the same day where the member's 30-day history is predominantly
    non-round (round ratio < 30%).

Threshold source (rule 1): TenantConfig.settings["maker_checker_threshold"],
read via maker_checker_service.get_threshold(tenant_id), the single
source of truth (defaults to 500,000 UGX per ADR-0025 §D1).

Table note: savings_transactions uses posted_at, not transaction_date.
SavingsTransaction has no direct member_id; the member is reached via
SavingsAccount.member_id.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func

from ..registry import register_rule
from ..types import AlertContext, AlertDraft

_STRUCTURING_WINDOW = timedelta(hours=24)
_STRUCTURING_MIN_COUNT = 3
_STRUCTURING_BAND_LOW = Decimal("0.8")

_RAPID_WINDOW = timedelta(seconds=60)
_RAPID_MIN_COUNT = 5
_RAPID_LOOKBACK = timedelta(hours=24)

_BASELINE_LOOKBACK = timedelta(days=90)
_BASELINE_MULTIPLIER = Decimal("5")
_BASELINE_MIN_HISTORY = 5

_ROUND_MIN_COUNT = 3
_ROUND_LOOKBACK_DAYS = 1
_ROUND_HISTORY_DAYS = 30
_ROUND_HISTORY_MAX_RATIO = 0.3
_ROUND_DIVISOR = Decimal("100000")


def _member_id_for_account(account_id):
    from app.extensions import db
    from app.tenants.savings.models import SavingsAccount

    acct = db.session.get(SavingsAccount, account_id)
    return acct.member_id if acct else None


@register_rule("tx.structuring_threshold", "transaction", "P2", "event")
def tx_structuring_threshold(ctx: AlertContext):
    """3+ transactions within 24h, each in [80%, 100%) of the threshold."""
    if ctx.tenant_id is None:
        return None
    payload = ctx.payload or {}
    account_id = payload.get("account_id")
    amount = payload.get("amount")
    if account_id is None or amount is None:
        return None

    member_id = _member_id_for_account(account_id)
    if member_id is None:
        return None

    from app.tenants.savings.services.maker_checker_service import (
        get_threshold,
    )

    threshold = Decimal(get_threshold(ctx.tenant_id))
    band_low = threshold * _STRUCTURING_BAND_LOW
    try:
        amt = Decimal(str(amount))
    except (ValueError, TypeError):
        return None
    if not (band_low <= amt < threshold):
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    window_start = datetime.now(UTC) - _STRUCTURING_WINDOW
    count = (
        sess.query(func.count(SavingsTransaction.id))
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsAccount.member_id == member_id)
        .filter(SavingsTransaction.posted_at >= window_start)
        .filter(SavingsTransaction.amount >= band_low)
        .filter(SavingsTransaction.amount < threshold)
        .scalar()
    )
    if count is None or count < _STRUCTURING_MIN_COUNT:
        return None

    return AlertDraft(
        rule_id="tx.structuring_threshold",
        tenant_id=ctx.tenant_id,
        category="transaction",
        severity="P2",
        summary=(
            f"Structuring suspected: {count} transactions near "
            f"{threshold} UGX in 24h (member {member_id})"
        ),
        detail={
            "member_id": member_id,
            "threshold_ugx": str(threshold),
            "band_low_ugx": str(band_low),
            "window_hours": int(_STRUCTURING_WINDOW.total_seconds() // 3600),
            "occurrence_count": int(count),
            "triggering_transaction": {
                "account_id": int(account_id),
                "amount": str(amt),
            },
        },
        dedupe_key=f"tx.structuring_threshold:member={member_id}",
        entity_type="member",
        entity_id=member_id,
    )


@register_rule("tx.rapid_succession", "transaction", "P3", "batch")
def tx_rapid_succession(ctx: AlertContext):
    """5+ transactions by the same member within any 60s window, last 24h."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    window_start = datetime.now(UTC) - _RAPID_LOOKBACK
    rows = (
        sess.query(
            SavingsAccount.member_id,
            SavingsTransaction.posted_at,
        )
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsTransaction.posted_at >= window_start)
        .order_by(SavingsAccount.member_id, SavingsTransaction.posted_at)
        .all()
    )
    by_member = defaultdict(list)
    for member_id, posted_at in rows:
        by_member[member_id].append(posted_at)

    hits = []
    for member_id, times in by_member.items():
        times.sort()
        for i in range(len(times)):
            j = i
            while j + 1 < len(times) and times[j + 1] - times[i] <= _RAPID_WINDOW:
                j += 1
            count = j - i + 1
            if count >= _RAPID_MIN_COUNT:
                hits.append(
                    {
                        "member_id": member_id,
                        "window_start": times[i].isoformat(),
                        "window_end": times[j].isoformat(),
                        "count": count,
                    }
                )
                break

    if not hits:
        return None
    worst = max(hits, key=lambda h: h["count"])

    return AlertDraft(
        rule_id="tx.rapid_succession",
        tenant_id=ctx.tenant_id,
        category="transaction",
        severity="P3",
        summary=(
            f"Rapid succession: {worst['count']} transactions in 60s "
            f"(member {worst['member_id']})"
        ),
        detail={
            "member_id": worst["member_id"],
            "window_start": worst["window_start"],
            "window_end": worst["window_end"],
            "count": worst["count"],
            "other_members_hit": [h["member_id"] for h in hits if h is not worst],
        },
        dedupe_key=f"tx.rapid_succession:member={worst['member_id']}",
        entity_type="member",
        entity_id=worst["member_id"],
    )


@register_rule("tx.outlier_baseline", "transaction", "P2", "batch")
def tx_outlier_baseline(ctx: AlertContext):
    """Member with a 24h transaction > 5x their 90-day median."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    now = datetime.now(UTC)
    recent_start = now - timedelta(hours=24)
    baseline_start = now - _BASELINE_LOOKBACK

    recent_rows = (
        sess.query(
            SavingsAccount.member_id,
            SavingsTransaction.amount,
        )
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsTransaction.posted_at >= recent_start)
        .all()
    )
    if not recent_rows:
        return None

    by_member_recent = {}
    for member_id, amount in recent_rows:
        prev = by_member_recent.get(member_id)
        if prev is None or amount > prev:
            by_member_recent[member_id] = amount

    baseline_rows = (
        sess.query(
            SavingsAccount.member_id,
            SavingsTransaction.amount,
        )
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsTransaction.posted_at >= baseline_start)
        .filter(SavingsTransaction.posted_at < recent_start)
        .all()
    )
    by_member_baseline = defaultdict(list)
    for member_id, amount in baseline_rows:
        by_member_baseline[member_id].append(amount)

    hits = []
    for member_id, recent_max in by_member_recent.items():
        baseline = by_member_baseline.get(member_id, [])
        if len(baseline) < _BASELINE_MIN_HISTORY:
            continue
        median = _median(baseline)
        if median is None or median <= 0:
            continue
        ratio = recent_max / median
        if ratio > _BASELINE_MULTIPLIER:
            hits.append(
                {
                    "member_id": member_id,
                    "recent_max_ugx": str(recent_max),
                    "median_ugx": str(median),
                    "ratio": float(ratio),
                    "baseline_samples": len(baseline),
                }
            )

    if not hits:
        return None
    worst = max(hits, key=lambda h: h["ratio"])

    return AlertDraft(
        rule_id="tx.outlier_baseline",
        tenant_id=ctx.tenant_id,
        category="transaction",
        severity="P2",
        summary=(
            f"Transaction {worst['ratio']:.1f}x member baseline " f"(member {worst['member_id']})"
        ),
        detail={
            "member_id": worst["member_id"],
            "recent_max_ugx": worst["recent_max_ugx"],
            "median_ugx": worst["median_ugx"],
            "ratio": worst["ratio"],
            "baseline_samples": worst["baseline_samples"],
            "other_members_hit": [h["member_id"] for h in hits if h is not worst],
        },
        dedupe_key=f"tx.outlier_baseline:member={worst['member_id']}",
        entity_type="member",
        entity_id=worst["member_id"],
    )


@register_rule("tx.round_amount_burst", "transaction", "P3", "batch")
def tx_round_amount_burst(ctx: AlertContext):
    """3+ round amounts today where history shows non-round pattern."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.savings.models import (
        SavingsAccount,
        SavingsTransaction,
    )

    now = datetime.now(UTC)
    day_start = (now - timedelta(days=_ROUND_LOOKBACK_DAYS)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    history_start = now - timedelta(days=_ROUND_HISTORY_DAYS)

    recent_rows = (
        sess.query(
            SavingsAccount.member_id,
            SavingsTransaction.amount,
        )
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsTransaction.posted_at >= day_start)
        .all()
    )
    if not recent_rows:
        return None

    by_member_today = defaultdict(list)
    for member_id, amount in recent_rows:
        by_member_today[member_id].append(amount)

    history_rows = (
        sess.query(
            SavingsAccount.member_id,
            SavingsTransaction.amount,
        )
        .join(
            SavingsAccount,
            SavingsAccount.id == SavingsTransaction.account_id,
        )
        .filter(SavingsTransaction.posted_at >= history_start)
        .filter(SavingsTransaction.posted_at < day_start)
        .all()
    )
    by_member_history = defaultdict(list)
    for member_id, amount in history_rows:
        by_member_history[member_id].append(amount)

    hits = []
    for member_id, todays in by_member_today.items():
        rounds = [a for a in todays if _is_round(a)]
        if len(rounds) < _ROUND_MIN_COUNT:
            continue
        history = by_member_history.get(member_id, [])
        if len(history) < _BASELINE_MIN_HISTORY:
            continue
        hist_round_ratio = sum(1 for a in history if _is_round(a)) / len(history)
        if hist_round_ratio >= _ROUND_HISTORY_MAX_RATIO:
            continue
        hits.append(
            {
                "member_id": member_id,
                "today_round_count": len(rounds),
                "today_total_count": len(todays),
                "historical_round_ratio": hist_round_ratio,
                "round_amounts": [str(a) for a in rounds[:10]],
            }
        )

    if not hits:
        return None
    worst = max(hits, key=lambda h: h["today_round_count"])

    return AlertDraft(
        rule_id="tx.round_amount_burst",
        tenant_id=ctx.tenant_id,
        category="transaction",
        severity="P3",
        summary=(
            f"Round-amount burst: {worst['today_round_count']} round "
            f"amounts today (member {worst['member_id']})"
        ),
        detail={
            "member_id": worst["member_id"],
            "today_round_count": worst["today_round_count"],
            "today_total_count": worst["today_total_count"],
            "historical_round_ratio": worst["historical_round_ratio"],
            "round_amounts": worst["round_amounts"],
            "other_members_hit": [h["member_id"] for h in hits if h is not worst],
        },
        dedupe_key=f"tx.round_amount_burst:member={worst['member_id']}",
        entity_type="member",
        entity_id=worst["member_id"],
    )


def _median(values):
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / Decimal("2")


def _is_round(amount) -> bool:
    """Round = multiple of 100,000 UGX (100k, 500k, 1M...)."""
    try:
        a = Decimal(str(amount))
    except (ValueError, TypeError):
        return False
    if a <= 0:
        return False
    return a % _ROUND_DIVISOR == 0
