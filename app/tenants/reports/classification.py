"""Classification constants for financial reports.

Sourced from ADR-0041 §D6. Every source_kind in KNOWN_SOURCE_KINDS must
have an entry in CASH_FLOW_CATEGORY; CashFlowService raises
ReportError("unclassified_source_kind") otherwise.

ACCOUNT_OWNERSHIP is not here yet — ADR-0043 §D3 adds it in Part 3,
alongside the manual-adjustment service that first needs it.
"""


class ReportError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# Accounts that represent cash. The cash flow statement's
# "net change in cash + beginning cash = ending cash" identity sums
# journal lines on exactly these codes.
CASH_ACCOUNTS = frozenset({"1000", "1010", "1020", "1050"})


# Maps each source_kind in KNOWN_SOURCE_KINDS to one of the three
# cash-flow categories. Direction (inflow vs outflow) is derived from
# the sign of the cash movement, not encoded here.
#
# Some source kinds in KNOWN_SOURCE_KINDS are reserved but never
# actually posted in production (e.g. cash.open has no journal entry per
# ADR-0027). They still need a category so the guard does not raise.
# Operating is the safe default for reserved cash-adjacent kinds;
# financing is the correct classification for equity movements.
CASH_FLOW_CATEGORY = {
    # ---- Operating: savings -----------------------------------------
    "savings.deposit": "operating",
    "savings.withdrawal": "operating",
    "savings.interest": "operating",
    "savings.fee": "operating",
    "savings.posting": "operating",
    "savings.transfer": "operating",
    # ---- Operating: loans -------------------------------------------
    "loans.disbursement": "operating",
    "loans.repayment": "operating",
    "loans.interest": "operating",
    "loans.penalty": "operating",
    "loans.provision": "operating",
    "loans.writeoff": "operating",
    "loans.recovery": "operating",
    "loans.fee": "operating",
    "loans.credit_withdrawal": "operating",
    "loans.credit_transfer": "operating",
    # ---- Operating: cash --------------------------------------------
    "cash.session.close.variance.short": "operating",
    "cash.session.close.variance.over": "operating",
    "cash.in": "operating",
    "cash.out": "operating",
    "cash.open": "operating",
    "cash.close": "operating",
    "cash.transfer": "operating",
    "cash.variance": "operating",
    # ---- Operating: bank --------------------------------------------
    "bank.deposit": "operating",
    "bank.withdrawal": "operating",
    "bank.transfer": "operating",
    "bank.reconciliation": "operating",
    "bank.interest": "operating",
    # ---- Operating: journal adjustments -----------------------------
    "journal.adjustment": "operating",
    # ---- Operating: period close (ADR-0044) -------------------------
    # Formal classification only. The closing entry zeroes income and
    # expense accounts against 3000 Retained Earnings and never touches
    # a cash account, so it is filtered out of the cash flow statement by
    # the CASH_ACCOUNTS predicate regardless of this category. Operating
    # matches the "safe default" convention for non-cash kinds.
    "period.close": "operating",
    # ---- Financing: member capital and dividends --------------------
    "shares.purchase": "financing",
    "shares.redemption": "financing",
    "shares.dividend": "financing",
    "shares.transfer": "financing",
    "dividends.declaration": "financing",
    "dividends.payment": "financing",
}

# Section structure for the income statement per ADR-0041 §D3.
# Each section has:
#   - key: identifier for template dispatch and tests
#   - label: section header shown on the statement
#   - lines: (code, label, contra) triples, in display order
#   - subtotal_label: what the section subtotal row says
#   - subtotal_kind: "difference" (non-contra minus contra) or "sum"
#   - net_income_sign: +1 to add the subtotal to net income, -1 to subtract
#
# "difference" is only used by MEMBER FINANCE INCOME, where an expense
# line (5000) is subtracted from an income line (4000). Every other
# section uses "sum" because all its lines contribute in the same
# direction.
INCOME_STATEMENT_SECTIONS = (
    {
        "key": "member_finance_income",
        "label": "MEMBER FINANCE INCOME",
        "lines": (
            {"code": "4000", "label": "Interest Income — Loans", "contra": False},
            {"code": "5000", "label": "Interest Expense — Savings", "contra": True},
        ),
        "subtotal_label": "Net Member Finance Income",
        "subtotal_kind": "difference",
        "net_income_sign": 1,
    },
    {
        "key": "other_income",
        "label": "OTHER INCOME",
        "lines": (
            {"code": "4010", "label": "Fees & Charges", "contra": False},
            {"code": "4020", "label": "Penalty Income", "contra": False},
            {"code": "5060", "label": "Loan Recoveries", "contra": False},
            {"code": "4030", "label": "Cash Over", "contra": False},
        ),
        "subtotal_label": "Total Other Income",
        "subtotal_kind": "sum",
        "net_income_sign": 1,
    },
    {
        "key": "operating_expenses",
        "label": "OPERATING EXPENSES",
        "lines": (
            {"code": "5010", "label": "Staff Costs", "contra": False},
            {"code": "5020", "label": "Administrative Expenses", "contra": False},
            {"code": "5030", "label": "Loan Loss Provision", "contra": False},
            {"code": "5040", "label": "Bad Debt Write-Off", "contra": False},
            {"code": "5051", "label": "Bank Charges", "contra": False},
            {"code": "5050", "label": "Cash Short", "contra": False},
        ),
        "subtotal_label": "Total Operating Expenses",
        "subtotal_kind": "sum",
        "net_income_sign": -1,
    },
)

# Balance sheet section structure per ADR-0041 §D4.
#
# Each section belongs to one "side" of the balance sheet:
#   - side="assets": subsections that sum into Total Assets
#     (current_assets, loan_portfolio)
#   - side="liabilities_and_equity": subsections that sum into
#     Total Liabilities and Total Equity separately (liabilities, equity)
#
# Contra-asset lines (1090 Allowance) sit in the loan_portfolio section
# with contra=True. Their display follows the asset convention (raw
# balance, which is negative for a normal contra), so the subtotal
# reduces by their magnitude without special-case subtraction logic.
BALANCE_SHEET_SECTIONS = (
    {
        "key": "current_assets",
        "label": "Current Assets",
        "lines": (
            {"code": "1000", "label": "Cash on Hand"},
            {"code": "1010", "label": "Bank \u2014 Main"},
            {"code": "1020", "label": "MoMo Collection"},
            {"code": "1050", "label": "Bank \u2014 In Transit"},
        ),
        "subtotal_label": "Total Current Assets",
        "side": "assets",
    },
    {
        "key": "loan_portfolio",
        "label": "Loan Portfolio",
        "lines": (
            {"code": "1100", "label": "Loans Receivable"},
            {"code": "1110", "label": "Interest Receivable"},
            {
                "code": "1090",
                "label": "Less: Allowance for Loan Losses",
                "contra": True,
            },
        ),
        "subtotal_label": "Net Loan Portfolio",
        "side": "assets",
    },
    {
        "key": "fixed_assets",
        "label": "Fixed Assets",
        "lines": ({"code": "1200", "label": "Fixed Assets"},),
        "subtotal_label": "Total Fixed Assets",
        "side": "assets",
    },
    {
        "key": "liabilities",
        "label": "LIABILITIES",
        "lines": (
            {"code": "2000", "label": "Member Savings"},
            {"code": "2010", "label": "Member Shares"},
            {"code": "2020", "label": "Interest Payable"},
            {"code": "2030", "label": "Dividends Payable"},
            {"code": "2050", "label": "Member Loan Credits"},
        ),
        "subtotal_label": "Total Liabilities",
        "side": "liabilities_and_equity",
    },
    {
        "key": "equity",
        "label": "EQUITY",
        "lines": ({"code": "3000", "label": "Retained Earnings"},),
        "subtotal_label": "Total Equity",
        "side": "liabilities_and_equity",
    },
)
# Human-readable labels for source kinds in the cash flow statement.
# Falls back to a derived label (dots/underscores to spaces) for any
# source_kind not listed here. Curated so ADR-0041 §D5's illustrative
# table's labels are preserved without a code change per new kind.
CASH_FLOW_LABELS = {
    # Operating: savings
    "savings.deposit": "Savings deposits",
    "savings.withdrawal": "Savings withdrawals",
    "savings.interest": "Savings interest paid",
    "savings.fee": "Savings fees",
    "savings.posting": "Savings postings",
    "savings.transfer": "Savings transfers",
    # Operating: loans
    "loans.disbursement": "Loan disbursements",
    "loans.repayment": "Loan repayments",
    "loans.interest": "Interest received on loans",
    "loans.penalty": "Penalties received",
    "loans.provision": "Loan loss provisions",
    "loans.writeoff": "Loan write-offs",
    "loans.recovery": "Loan recoveries",
    "loans.fee": "Loan fees",
    "loans.credit_withdrawal": "Loan credit withdrawals",
    "loans.credit_transfer": "Loan credit transfers",
    # Operating: cash
    "cash.session.close.variance.short": "Cash short variances",
    "cash.session.close.variance.over": "Cash over variances",
    "cash.in": "Cash receipts",
    "cash.out": "Cash payments",
    "cash.open": "Cash drawer opened",
    "cash.close": "Cash drawer closed",
    "cash.transfer": "Cash transfers",
    "cash.variance": "Cash variances",
    # Operating: bank
    "bank.deposit": "Bank deposits",
    "bank.withdrawal": "Bank withdrawals",
    "bank.transfer": "Bank transfers",
    "bank.reconciliation": "Bank reconciliations",
    "bank.charge": "Bank charges",
    "bank.interest": "Bank interest received",
    # Operating: adjustments
    "journal.adjustment": "Manual adjustments",
    # Financing
    "shares.purchase": "Share purchases",
    "shares.redemption": "Share redemptions",
    "shares.dividend": "Share dividend declarations",
    "shares.transfer": "Share transfers",
    "dividends.declaration": "Dividend declarations",
    "dividends.payment": "Dividend payments",
}
