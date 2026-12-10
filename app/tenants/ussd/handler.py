"""POST /ussd/handler -- Africa's Talking USSD gateway (ADR-0050 section 5).

Stateless. AT replays the full `text` chain on every request. Each call
resolves the member by phone number (blind-index lookup) and dispatches
on the first token of the chain. Nothing persists between calls.

Tenant resolution: by subdomain. The resolver's `_from_subdomain` runs
on every request via `_install_request_hooks`, so `g.tenant` is already
populated by the time this view runs. No serviceCode -> tenant mapping
in v1 -- see R10 candidate in docs/23_handoff.md section 8.

Auth: none. The phone number is the authenticator (ADR section 5.3).
No token, no session, no OTP. If the phone resolves to an `active`
member of the current tenant, access is granted. Otherwise a
non-leaking "not registered" message is returned.

Session 1 scope: main menu + balance branch. Branches 2-4 return
"coming soon" / branch-visit terminal messages. Sessions 2-3 add the
mini-statement, loan status, and real-time latency measurement.
"""

from __future__ import annotations

from flask import Response, g, request

from app.extensions import csrf, db
from app.tenants.members.services.member_service import _normalize_phone
from app.tenants.members.services.search_service import SearchService
from app.tenants.savings.models import SavingsAccount
from app.tenants.shares.models import ShareAccount

from . import menu
from .blueprint import bp


def _format_response(body: str) -> Response:
    """AT expects text/plain. Body must start with CON or END."""
    return Response(body, mimetype="text/plain")


def _resolve_member(phone_number: str):
    """Return (member, None) on success, (None, error_kind) otherwise.

    error_kind is one of: "not_registered", "multiple_accounts".

    Normalizes the phone to E.164 before blind-index lookup so
    0700000001, 700000001, +256700000001, and 256700000001 all
    resolve to the same member. SearchService also normalizes, so
    this is defense-in-depth; the primary reason to do it here is
    determinism in the detection branch below.
    """
    if not phone_number:
        return None, "not_registered"

    try:
        normalized = _normalize_phone(phone_number)
    except Exception:
        return None, "not_registered"

    rows, _total, detected = SearchService.search(q=normalized, per_page=10)
    if detected != "phone":
        # Search matched nothing phone-shaped. The +256... string looks
        # like a phone but SearchService's detection didn't classify it
        # as such -- likely a data-shape edge case. Treat as unknown.
        return None, "not_registered"
    if not rows:
        return None, "not_registered"
    if len(rows) > 1:
        return None, "multiple_accounts"
    member = rows[0]
    if member.status != "active":
        # draft / pending_kyc / suspended / exited / deceased all map to
        # "not registered" from the caller's perspective. The specific
        # state is not disclosed -- same anti-enumeration posture used
        # everywhere else in the portal (ADR-0050 section 2.1).
        return None, "not_registered"
    return member, None


def _savings_total(member_id: int) -> str:
    total = (
        db.session.query(db.func.coalesce(db.func.sum(SavingsAccount.balance), 0))
        .filter(SavingsAccount.member_id == member_id)
        .scalar()
    )
    return str(total or "0.00")


def _shares_held(member_id: int) -> int:
    total = (
        db.session.query(db.func.coalesce(db.func.sum(ShareAccount.shares_held), 0))
        .filter(ShareAccount.member_id == member_id)
        .scalar()
    )
    return int(total or 0)


def _recent_transactions(member_id: int, n: int = 3):
    """Last N SavingsTransaction rows across all of the member's accounts.

    Joins through SavingsAccount so a member with multiple accounts sees
    a consolidated statement ordered by posted_at desc.
    """
    from app.tenants.savings.models import SavingsAccount, SavingsTransaction

    return (
        db.session.query(SavingsTransaction)
        .join(SavingsAccount, SavingsTransaction.account_id == SavingsAccount.id)
        .filter(SavingsAccount.member_id == member_id)
        .order_by(SavingsTransaction.posted_at.desc())
        .limit(n)
        .all()
    )


def _active_loan_info(member_id: int):
    """Return (loan, next_due_date, outstanding) for the member's active loan.

    Returns (None, None, None) if no active or in_arrears loan exists.
    next_due_date is the earliest due_date among pending/partial/overdue
    schedule rows; None if the schedule is fully paid (rare but possible
    for an interest-only or closed-but-not-flipped loan).
    """
    from decimal import Decimal

    from app.tenants.loans.models import Loan, LoanSchedule

    loan = (
        Loan.query.filter(Loan.member_id == member_id)
        .filter(Loan.status.in_(("active", "in_arrears")))
        .first()
    )
    if loan is None:
        return None, None, None

    next_row = (
        LoanSchedule.query.filter(LoanSchedule.loan_id == loan.id)
        .filter(LoanSchedule.status.in_(("pending", "partial", "overdue")))
        .order_by(LoanSchedule.due_date.asc())
        .first()
    )

    outstanding = (
        Decimal(loan.balance_principal or 0)
        + Decimal(loan.balance_interest or 0)
        + Decimal(loan.balance_penalty or 0)
    )
    return loan, (next_row.due_date if next_row else None), outstanding


@bp.route("/handler", methods=["POST"])
@csrf.exempt
def handler():
    tenant = getattr(g, "tenant", None)
    if tenant is None:
        # AT should always hit a configured subdomain. If not, return a
        # plain error -- do not leak which tenants exist.
        return _format_response("END Service unavailable.")

    phone = (request.form.get("phoneNumber") or "").strip()
    text = (request.form.get("text") or "").strip()

    member, err = _resolve_member(phone)
    if err is not None:
        body = (
            menu.render_not_registered()
            if err == "not_registered"
            else menu.render_multiple_accounts()
        )
        return _format_response(f"END {body}")

    parts = text.split("*") if text else []
    primary = parts[0].strip() if parts else ""
    secondary = parts[1].strip() if len(parts) > 1 else None

    # Empty chain: main menu.
    if primary == "":
        return _format_response(f"CON {menu.render_main_menu(tenant.name)}")

    # 1. Balance.
    if primary == "1":
        body = menu.render_balance(
            _savings_total(member.id),
            _shares_held(member.id),
        )
        return _format_response(f"END {body}")

    # 2. Mini-statement.
    if primary == "2":
        if secondary == "0":
            return _format_response(f"CON {menu.render_main_menu(tenant.name)}")
        txns = _recent_transactions(member.id, n=3)
        if not txns:
            return _format_response(f"END {menu.render_no_transactions()}")
        return _format_response(f"CON {menu.render_mini_statement(txns)}")

    # 3. Loan status.
    if primary == "3":
        if secondary == "0":
            return _format_response(f"CON {menu.render_main_menu(tenant.name)}")
        loan, next_due, outstanding = _active_loan_info(member.id)
        if loan is None:
            return _format_response(f"END {menu.render_no_active_loan()}")
        return _format_response(f"CON {menu.render_loan_status(outstanding, next_due)}")

    # 4. Apply for loan -- terminal per ADR section 5.4.
    if primary == "4":
        return _format_response(f"END {menu.render_apply_terminal()}")

    # 0. Exit.
    if primary == "0":
        return _format_response(f"END {menu.render_goodbye(tenant.name)}")

    return _format_response(f"END {menu.render_invalid_option()}")
