"""Pure rendering functions for the USSD menu tree (ADR-0050 section 5.4).

No state, no DB access. Every function returns a plain string. The
handler chooses CON vs END and prefixes accordingly.
"""

from __future__ import annotations


def format_ugx(amount) -> str:
    """Compact UGX for USSD (no decimals; screens are ~160 chars)."""
    try:
        n = int(float(str(amount)))
    except (TypeError, ValueError):
        return "UGX 0"
    return f"UGX {n:,}"


def render_main_menu(tenant_name: str) -> str:
    """Main menu. Two lines fit comfortably; USSD renders multiline."""
    return (
        f"{tenant_name}\n"
        "1. Balance\n"
        "2. Mini-statement\n"
        "3. Loan status\n"
        "4. Apply for loan"
    )


def render_balance(savings_total: str, shares_held: int) -> str:
    """Balance branch: savings sum + shares held (ADR section 5.4)."""
    return f"Savings: {format_ugx(savings_total)}\n" f"Shares: {shares_held} held"


def render_coming_soon(feature: str) -> str:
    return f"{feature} is coming soon. Visit your branch for now."


def render_apply_terminal() -> str:
    """ADR section 5.4: USSD is read-heavy, single-write. Application
    stays branch/portal -- multi-screen form exceeds practical USSD UX."""
    return "Visit your branch or use the member portal to apply."


def render_not_registered() -> str:
    return "This number is not registered. Visit your branch."


def render_multiple_accounts() -> str:
    return "Multiple accounts use this number. Visit your branch."


def render_invalid_option() -> str:
    return "Invalid option. Please try again."


def render_goodbye(tenant_name: str) -> str:
    return f"Thank you for using {tenant_name}."


def render_mini_statement(txns) -> str:
    """Last 3 transactions, one per line, plus back option.

    txns: list of objects with .kind, .amount, .posted_at attributes.
    Fits comfortably in USSD width (~160 chars per screen).
    """
    lines = ["Last 3 transactions:"]
    for t in txns:
        when = t.posted_at.strftime("%d/%m") if t.posted_at else "??"
        sign = "+" if t.kind in ("deposit", "interest") else "-"
        # format_ugx returns "UGX 12,500"; strip prefix for compactness.
        amt = format_ugx(t.amount).replace("UGX ", "")
        lines.append(f"{when} {sign}{amt} {t.kind}")
    lines.append("0. Back")
    return "\n".join(lines)


def render_loan_status(outstanding, next_due) -> str:
    """Active loan summary plus back option."""
    lines = ["Active loan:"]
    lines.append(f"Outstanding: {format_ugx(outstanding)}")
    if next_due is not None:
        lines.append(f"Next due: {next_due.strftime('%d/%m/%Y')}")
    lines.append("0. Back")
    return "\n".join(lines)


def render_no_transactions() -> str:
    return "No transactions yet."


def render_no_active_loan() -> str:
    return "No active loans."
