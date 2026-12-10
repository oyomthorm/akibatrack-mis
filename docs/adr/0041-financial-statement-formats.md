# ADR-0041: Financial Statement Formats

- **Status:** Accepted, implemented in Phase 5 Part 1 (tagged `v0.15.1-phase5-part1`, 2026-10-19). Post-implementation notes at the end of this document record the deviations from plan-as-written.
- **Date:** Phase 5 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the journal these statements read
  - ADR-0037 (loan GL posting map) — the loan movements reflected in the statements
  - ADR-0039 (bank accounts and integration interfaces) — the bank_accounts schema Phase 5 reconciles against
  - docs/21_development_phases.md — Phase 5 scope
  - docs/phase4_complete.md §20 Appendix E — Phase 5 handoff stub
  - docs/phase3_state.md §5 — known gaps list
  - app/tenants/accounting/services/gl_service.py — KNOWN_SOURCE_KINDS
  - app/core/tenancy/provisioning.py — DEFAULT_GL_ACCOUNTS

## Context

Phase 3 introduced the journal. Phase 4 extended it to loans. Every money
movement posts a balanced entry inline, and the trial balance has balanced
at the end of every one of the 1,370 tests in the suite. The journal is
now the single source of truth for what the SACCO's books say.
Phase 5 must turn that journal into the three artifacts an accountant,
auditor, or regulator actually reads:
Income Statement — what did the SACCO earn over a period?
Balance Sheet — what does the SACCO own and owe as of a date?
Cash Flow Statement — where did cash come from, and where did it go?
The trial-balance viewer built in Phase 3 Part 8 is not these statements.
It lists every account's net position; it does not group accounts into
sections, compute subtotals, present a comparative column, or state the
accounting equation as an invariant. The Phase 5 exit criteria require
more than a trial balance.
What the chart gives us
DEFAULT_GL_ACCOUNTS holds 26 entries at Phase 4 close. Their types:
| Type | Codes |
|---|---|
| Asset | 1000, 1010, 1020, 1050, 1100, 1110 |
| Asset (contra) | 1090 |
| Liability | 2000, 2010, 2050 |
| Equity | 3000 |
| Income | 4000, 4010, 4020, 4030, 5060 |
| Expense | 5000, 5030, 5040, 5050, 5051 |
The classification constant in this ADR must cover all of them, not
just the ones exercised by Phase 3 and Phase 4 movements. An account with
zero activity still appears on the statements — a balance sheet with a
missing line is worse than a balance sheet with a zero line.
The format question
Three separable decisions sit under "format":
Which statements? Income, balance sheet, cash flow are the standard
    three. The trial balance and general-ledger detail already exist and
    are not re-specified here.
Which rendering? HTML-first (server-rendered, printer-friendly
    enough for the auditor to print), with CSV export. PDF is a separate
    pipeline (headless renderer, layout, pagination) that has no owner yet.
Which comparative periods? A statement without a comparative column
    is almost useless to an auditor, but the exact comparative basis (prior
    period, prior year, budget) is a design choice.
The period question
journal_lines already carries posting_date. A statement for
start_date .. end_date is a sum over journal_lines filtered by that
range. No new schema is needed to produce any of the three statements.
The cash flow question
The cash flow statement is the only one with a genuine method choice.
Two standard methods exist:
Indirect: start from net income, add back non-cash items, adjust
    for changes in working capital. Requires classifying every balance-sheet
    account by its cash-flow impact.
Direct: list every cash receipt and cash payment, classified by
    activity. Requires classifying every cash movement by its counterparty
    activity.
The journal already carries source_kind on every entry. source_kind
is the classification axis. A direct-method cash flow is a sum over
journal_lines grouped by the source_kind of the parent entry, with a
small constant mapping each source_kind to operating / investing /
financing. That is materially simpler to build, easier to audit (each
flow ties to a specific entry), and equally acceptable to UMRA.
The permission question
report.* is declared in app/core/security/rbac.py but unused. Phase 5
is where it activates. The question is whether to grant one wildcard
permission (report.*) to four roles, or two specific permissions
(report.view, report.export) so the accountant can be trusted with
exports while a teller cannot see the books at all.
What this ADR does not decide
The following are out of scope and belong to their own ADRs:
Bank reconciliation workflow (ADR-0042).
Manual journal entries (ADR-0043).
Period close and fiscal year locks (ADR-0044).
Bank account GL codes (ADR-0045).
PDF rendering (Phase 9 alongside UMRA returns).
This ADR decides the statements themselves.

## Decision

### D1 — Three statements, HTML-first, with CSV export

Phase 5 delivers:
| Statement | Route | Period semantics |
|---|---|---|
| Income Statement | GET /reports/income-statement | start_date .. end_date |
| Balance Sheet | GET /reports/balance-sheet | as_of date |
| Cash Flow Statement | GET /reports/cash-flow | start_date .. end_date |
Each renders a server-side Jinja template. Each has a .csv sibling at
the same route with ?format=csv. A landing page at GET /reports/
lists the three.
PDF is deferred to Phase 9. The server-side PDF pipeline is a distinct
piece of infrastructure (headless renderer, layout, pagination, font
embedding, signature/checksum) that has no owner and no requirement until
UMRA returns. Building it in Phase 5 would double the phase without
producing a verifiable exit criterion. The HTML view is print-friendly
enough that an auditor can print it to PDF from their browser; the .csv
covers the spreadsheet-auditor case. Phase 9, alongside the UMRA returns
which are required to be filed as PDF, is the right time to build the
pipeline once and use it for both.

### D2 — Every account is shown, in every statement, at its natural place

No statement filters out zero-balance accounts. An asset account with a
zero balance is shown as 0.00. The chart is the shape of the statement,
not the current data.
Why: a balance sheet that omits a zero line is not comparable across
periods. An auditor reading "Assets: 150,000" must be able to see which
asset accounts sum to 150,000, including the ones contributing zero,
because a missing line is indistinguishable from a deleted account.
Consequence: every statement is the same length every time. Column
alignment is stable. The page is longer than strictly necessary; the
clarity is worth it.

### D3 — Income statement sections and subtotals

The income statement follows the SACCO income statement convention: cost
of funds subtracted from interest income first, non-interest income and
expenses after.
```text
MEMBER FINANCE INCOME
  Interest Income — Loans             4000
  Interest Expense — Savings          5000   (contra)
  ===================================================
  Net Member Finance Income
OTHER INCOME
  Fees & Charges                      4010
  Penalty Income                      4020
  Loan Recoveries                     5060
  Cash Over                           4030
  ===================================================
  Total Other Income
OPERATING EXPENSES
  Loan Loss Provision                 5030
  Bad Debt Write-Off                  5040
  Bank Charges                        5051
  Cash Short                          5050
  ===================================================
  Total Operating Expenses
NET INCOME
```

Sign convention: debits reduce net income, credits increase it. Income
accounts carry a credit balance; expense accounts carry a debit balance.
The service renders income as positive when the account has a credit
balance, and expenses as positive when the account has a debit balance.
The Net Member Finance Income line is 4000 − 5000; NET INCOME is
(4000 − 5000) + (4010 + 4020 + 5060 + 4030) − (5030 + 5040 + 5051 + 5050).
If a period contains a reversing entry, the reversal nets against the
original; the statement shows the net. Correct by construction, per
ADR-0028 §D4.

### D4 — Balance sheet sections and subtotals

```text
ASSETS
Current Assets
  Cash on Hand                        1000
  Bank — Main                         1010
  MoMo Collection                     1020
  Bank — In Transit                   1050
  ===================================================
  Total Current Assets
Loan Portfolio
  Loans Receivable                    1100
  Interest Receivable                 1110
  Less: Allowance for Loan Losses     1090   (contra)
  ===================================================
  Net Loan Portfolio
TOTAL ASSETS
LIABILITIES
  Member Savings                      2000
  Member Shares                       2010
  Member Loan Credits                 2050
  ===================================================
  Total Liabilities
EQUITY
  Retained Earnings                   3000
  Current Period Net Income           (computed)
  ===================================================
  Total Equity
TOTAL LIABILITIES AND EQUITY
The accounting equation Total Assets = Total Liabilities + Total Equity
is asserted in the service. It cannot fail if the trial balance is zero
(it is a rearrangement of the same rows), but the assertion catches the
case where the chart classification and the accounting equation disagree
— the kind of bug where a new account is added with the wrong type and
its balance falls through to nowhere.
```

Retained Earnings vs Current Period Net Income. The line labelled
Retained Earnings is the balance of account 3000. The line labelled
Current Period Net Income is the same computed value the income
statement reports for the period from the first day of the current
fiscal year through the as-of date. This is robust to whether period
close has run:
    If period close has not run for the current year, 3000 holds the
    retained earnings from prior years, and the IS accounts still carry
    the current year's income. The BS shows both lines and the equity total
    is correct.
    If period close has run, the IS accounts have been zeroed to 3000,
    and the current-period line is zero. Total equity is unchanged.
    If a period close runs mid-year (a later-phase scenario), the current-
    period line shows income since the close; 3000 shows income before it.
This structure is the one that requires the least coordination with the
period-close ADR (ADR-0044). Whatever that ADR decides, the balance sheet
remains correct without modification.

### D5 — Cash flow statement uses the direct method, classified by source_kind

Every journal_lines row on a cash account represents a cash receipt or
cash payment. Every such row belongs to a journal_entries row that
carries a source_kind. The cash flow statement sums cash lines, groups
them by the source_kind of their entry, and classifies each source_kind
into one of three activities.
```text
OPERATING ACTIVITIES
  Savings deposits (savings.deposit)
  Savings withdrawals (savings.withdrawal)
  Savings interest paid (savings.interest)
  Loan disbursements (loans.disbursement)
  Loan repayments (loans.repayment)
  Interest received (loans.interest)                  [see note]
  Penalty received (loans.penalty)                    [see note]
  Loan recoveries (loans.recovery)
  Cash variances (cash.session.close.variance.*)
  Bank charges and adjustments (bank.*)
  ===================================================
  Net Cash from Operating Activities
INVESTING ACTIVITIES
  (none in Phase 5)
  ===================================================
  Net Cash from Investing Activities
FINANCING ACTIVITIES
  Share purchases (shares.purchase)
  Share redemptions (shares.redemption)
  Dividends paid (shares.dividend)
  ===================================================
  Net Cash from Financing Activities
NET CHANGE IN CASH
CASH AT BEGINNING OF PERIOD
CASH AT END OF PERIOD
```

Note on accrual-based source kinds. loans.interest and
loans.penalty accrue to account 1110 (Interest Receivable), which is
not a cash account. A monthly accrual entry has no cash line, so
it does not appear in the cash flow statement. A repayment (which debits
cash) does appear; the allocation of the repayment across penalty,
interest, and principal happened at the accrual or repayment level, but
the cash flow sees only the cash entry. This is correct — accrual
accounting does not generate cash flow. The cash flow statement reflects
only entries that actually touch account 1000, 1010, 1020, or 1050.
Direction is derived from the sign of the cash movement, not encoded
per source_kind. A savings.deposit entry debits cash (inflow); a
savings.withdrawal entry credits cash (outflow). The classification
constant maps source_kind to category, not direction.
The three categories are:
Operating: all savings, loans, and cash movements. In a SACCO's
    banking business, deposits and loans are the operating cycle.
Investing: none in Phase 5. When fixed assets or held-to-maturity
    investments arrive, they join this category.
Financing: member share capital and dividends. Member shares are
    classified as a liability in the seeded chart (ADR-0028 §D7); the cash
    flow treats the inflow of member capital as financing, which is the
    standard classification for share capital even when the balance sheet
    models it as withdrawable.
Cash flow reconciles to the change in cash. Net change in cash + Beginning cash = Ending cash, where Beginning cash and Ending cash are
the sum of accounts 1000, 1010, 1020, 1050 at the two boundary dates.
The service asserts this identity. It cannot fail if the trial balance is
zero; it fails if a new source_kind is added and not classified, or if
the cash account set is extended and not updated. Both failures are
correctness bugs, and both surface as a failed assertion at report time.

### D6 — Classification constants are complete and enforced

Two constants live in app/tenants/reports/classification.py:
```python
CASH_ACCOUNTS = frozenset({"1000", "1010", "1020", "1050"})
CASH_FLOW_CATEGORY = {
    # Operating
    "savings.deposit": "operating",
    "savings.withdrawal": "operating",
    "savings.interest": "operating",
    "loans.disbursement": "operating",
    "loans.repayment": "operating",
    "loans.interest": "operating",
    "loans.penalty": "operating",
    "loans.provision": "operating",
    "loans.writeoff": "operating",
    "loans.recovery": "operating",
    "loans.credit_withdrawal": "operating",
    "loans.credit_transfer": "operating",
    "cash.session.close.variance.short": "operating",
    "cash.session.close.variance.over": "operating",
    "journal.adjustment": "operating",
    # Financing
    "shares.purchase": "financing",
    "shares.redemption": "financing",
    "shares.dividend": "financing",
}
```

Every source_kind in KNOWN_SOURCE_KINDS must have an entry here. The
CashFlowService raises ReportError("unclassified_source_kind") if it
encounters one that does not. This mirrors the KNOWN_SOURCE_KINDS
guard added in Phase 4 Part 8 (ADR-0037 §D11): a typo in source_kind
is caught at post() time; a forgotten classification is caught at report
time. Both fail loudly.
Reversals (<kind>.reversal) inherit the base kind's classification.
The test.* namespace is classified as operating. Production never emits
it; the tests need to see something.

### D7 — Comparative periods: prior period and prior year-end

Every statement renders two columns: the current period and a comparative
period.
| Statement | Comparative basis |
|---|---|
| Income Statement | Same-length period immediately preceding the current period |
| Cash Flow Statement | Same as income statement |
| Balance Sheet | Prior fiscal year-end (December 31 of the year preceding the as-of date) |
The fiscal year is the calendar year, January 1 to December 31. This
is the Ugandan standard for SACCOs and matches the default in the trial-
balance viewer's date picker. A configurable fiscal year is deferred to
ADR-0044 (period close), which will introduce accounting_periods with
a start and end date per tenant.
A three-column layout (current, prior period, prior year) was considered
and rejected: it does not fit a standard A4 page at audit-legible font
size, and the auditor who wants the prior year can change the as-of date.

### D8 — The statements read from journal_lines, computed at render time

No materialisation. No snapshot table. No nightly job. Every page load
computes the statements from journal_lines filtered by tenant and date
range.
Why this is fast enough: journal_lines is indexed on (tenant_id, entry_id) and (tenant_id, account_id). A statement is a sum over one
tenant's lines in a date range. At Phase 5 volumes (a SACCO doing ~1,000
transactions/month, a few years in), that is a few thousand rows per
statement, which Postgres aggregates in a few milliseconds. A materialised
view would be a performance optimisation with no target metric to justify
it.
When to revisit: if a large tenant's balance sheet takes more than
~500 ms to render, add a materialised monthly summary (deferred — see
Revisit criteria).

### D9 — Permission model: report.view and report.export

Two new permissions, activated by adding them to the RBAC seed constant:
| Permission | tenant_admin | manager | accountant | auditor | others |
|---|---|---|---|---|---|
| report.view | yes | yes | yes | yes | no |
| report.export | yes | yes | yes | yes | no |
report.view gates the HTML pages. report.export gates the ?format=csv
variant. Both are held by the same four roles at Phase 5; the split exists
so a future ADR can grant read-only access to a loan officer (who needs
to see a member's savings summary) without granting export (which leaks
the whole chart to a downloadable file).
The report.* wildcard in rbac.py is preserved as the namespace; the
seed constant adds the two specific permissions.
Route decorators use the new permissions directly:
```python
@bp.route("/reports/income-statement")
@permission_required("report.view")
def income_statement(): ...
@bp.route("/reports/income-statement", methods=["GET"])
@permission_required("report.export")
def income_statement_csv(): ...   # dispatched by ?format=csv
```

### D10 — Every statement respects RLS and tenant scoping

The reports are tenant-scoped like every other Phase 3–4 read. No
include_all_tenants shortcut. No platform-admin exception beyond the
existing one in base.py's RLS listener (which is a platform-console
concern, not a reports concern). A SACCO's statements are that SACCO's.
The route prefix is /reports/, not /platform/reports/. These are
tenant-facing.

### D11 — CSV export matches the rendered statement, column-for-column

The .csv variant emits the same sections, the same subtotals, the same
two-column layout as the HTML, with one concession: it prepends a
Section and a Line column so an auditor can pivot. Example:
```csv
Section,Line,Code,Current,Comparative
MEMBER FINANCE INCOME,Interest Income — Loans,4000,150000.00,120000.00
MEMBER FINANCE INCOME,Interest Expense — Savings,5000,-30000.00,-25000.00
MEMBER FINANCE INCOME,Net Member Finance Income,,120000.00,95000.00
OTHER INCOME,Fees & Charges,4010,5000.00,4000.00
...
```

The CSV is a rendering of the same service output, not a separate query.
The two share the service layer and diverge only in the presenter. This
guarantees they cannot drift.

### D12 — An empty period is a valid period

If the requested period contains no journal activity, every line renders
zero and the totals render zero. The accounting equation still holds
(0 = 0 + 0). The cash flow is zero. This is a valid, correct statement
of a period in which nothing happened. It is not an error.
A user who picks a start date later than the end date sees a validation
error from the period-picker form. This is a form-input error, not a
statement-content error, and uses the standard form-validation path.

## Consequences

### Positive

The Phase 5 exit criteria are observable. "Balance sheet balances"
    is an assertion in BalanceSheetService.compute(); "income statement
    ties to net income change in retained earnings" is an assertion in the
    period-close ADR's implementation; "cash flow reconciles to change in
    cash" is an assertion in CashFlowService.compute(). Each fails loudly.
No new schema in this ADR. The three statements read existing
    tables. The migration head for the reports feature is the migration
    that landed for another Phase 5 ADR (reconciliation, period close, or
    bank GL codes). This ADR is pure application-layer work.
HTML-first is the smallest thing that satisfies the exit criteria.
The auditor sees a rendered statement. PDF is deferred to Phase 9
    without weakening the phase's verifiability.
CSV alongside HTML is cheap. The service returns a structured
    object; the presenter chooses HTML or CSV. No duplication.
Direct-method cash flow ties to source_kind. Each cash flow line
    corresponds to a set of journal entries whose source_kind is named on
    the same line. An auditor can trace from the cash flow statement to the
    journal in two clicks.
The classification constants are enforced at render time. A new
    source_kind that is not classified raises. A new cash account that is
    not in CASH_ACCOUNTS raises. Both are typos caught at the first
    report run, not six months later when an auditor notices a gap.
The balance sheet is robust to whether period close has run. The
    Retained Earnings + Current Period Net Income split is correct
    before and after ADR-0044's period close, without coordination between
    the two ADRs.

### Negative

The three statements duplicate some computation. IncomeStatement
    and BalanceSheetService both sum income accounts. This is a few
    aggregate queries duplicated across two services. The alternative (a
    unified FinancialStatementsService computing all three) would couple
    the three views and make the comparative-period logic harder to follow.
The duplication is small and honest.
CSV column layout is a deliverable, not an implementation detail.
    Once an auditor writes a spreadsheet macro against the layout, changing
    it is a breaking change. The Section, Line, Code, Current, Comparative
    layout is fixed by this ADR; a future change is a migration of
    consumer expectations.
A zero-balance account on every page is visual noise. A SACCO with
    a fixed-deposit account that has had no activity for a year still sees
    it on every balance sheet. This is the explicit trade (D2) for
    comparability.
The journal.adjustment classification is a stub. When ADR-0043
    (manual journal entries) lands, the classification of adjustments will
    be revisited. A manual entry that touches cash and a non-operating
    account (e.g., a correction to share capital) would be misclassified
    by the current constant. The mitigation is that manual adjustments are
    rare and auditors know to look at them; a full journal.adjustment.*
    sub-namespace is a follow-up if the stub proves insufficient.

### Neutral

The fiscal year is the calendar year. Uganda's standard. A
SACCO that runs a July-to-June year will need ADR-0044. The default
    is correct for the modal tenant.
The comparative column is not user-selectable. It is the prior
    period / prior year-end. An auditor who wants a different comparative
    changes the date range, not a dropdown.
The report landing page is a list of three links. It exists so that
    /reports/ is a valid URL. There is no dashboard, no "recent reports,"
    no scheduling. Phase 9 (regulatory returns) and Phase 8 (member portal)
    will add their own report entry points.

## Alternatives rejected

### A — PDF-first

Build the server-side PDF pipeline as the primary deliverable and treat
HTML as the source for the PDF.
Rejected. The PDF pipeline is a distinct piece of infrastructure
(headless Chrome / WeasyPrint, pagination, font embedding, signature)
that has no user until UMRA returns are filed. Building it in Phase 5
would take 2–3 days of the phase's time and produce a rendering layer
whose correctness cannot be verified by a test in the way an HTML
assertion can. HTML-first proves the service layer; PDF is a rendering
detail.

### B — Include the trial balance and GL detail as "statements"

Bundle the trial balance (already exists), a general ledger detail view
(not yet built), and the three statements into one "reports" deliverable.
Rejected. The trial balance exists at /accounting/trial-balance.
A GL detail view is not a statement — it is a drill-down. Mixing them
into the same ADR couples read-only aggregation (the statements) with
navigational drill-down (the ledger detail), which have different
permission profiles (an auditor who can view the BS may not need to see
every journal line). Ledger detail is a follow-up if a real tenant
requires it.

### C — Materialised monthly snapshots

Compute one row per (tenant, month, account) in a monthly_gl_summary
table, refreshed by a Celery job, and render statements from that.
Rejected for Phase 5. There is no volume that justifies it. A SACCO
with 26 accounts × 60 months is 1,560 rows per tenant; the journal is a
single indexed aggregate. Adding a materialisation layer adds a freshness
problem (reports run "as of yesterday"), a backfill problem (what about
years before the summary existed), and a correctness problem (the summary
can drift from the journal). The journal is the source of truth; the
statements should read it directly until measurement says otherwise.

### D — Indirect-method cash flow

Compute net income, add back non-cash items (provision expense), adjust
for changes in working capital (loans receivable, interest receivable,
member savings, member shares).
Rejected. The indirect method requires classifying every balance-sheet
account by cash-flow impact, which is a second classification constant
adjacent to CASH_ACCOUNTS. It is harder to audit — the reader must
trust that the working-capital adjustments are correct. The direct method
ties each line to a specific source_kind, which ties each line to a
specific set of journal entries. The direct method is also what the
journal itself supports most naturally, since every entry carries a
source_kind and every cash-touching entry is a discrete fact.

### E — Balance sheet and income statement only; skip cash flow

The two most-used statements are the income statement and the balance
sheet. Cash flow is used by lenders and by UMRA, not by the day-to-day
accountant.
Rejected. The Phase 5 scope explicitly names cash flow, and a
balance sheet + income statement without cash flow fails the "did the
cash change and can we say why?" question an auditor asks. The direct
method cash flow is a small addition (D5) once the classification
constant exists, which is needed anyway.

### F — Comparative-only, no current period

Some audits only ever look at the prior year. Render only the comparative.
Rejected. Nonsensical. The current period is the reason a statement
is rendered. The comparative is the annotation.

### G — Store generated statements as immutable artifacts

Every generated statement is saved to a financial_statements table with
a checksum, and the audit log records who generated it and when.
Rejected for Phase 5. The journal is already immutable (ADR-0028 §D4).
A statement is a view over immutable facts, not a new fact. Storing it
adds a second source of truth that can drift (if the rendering logic
changes, the stored statement no longer matches the journal). Auditors
who need an immutable artifact can print to PDF and archive it — the
artifact is their copy, not the platform's record. If Phase 9's UMRA
returns require filing-specific archival, that is Phase 9's concern and
its own ADR.

### H — One combined /reports/financials page

Render all three statements on one page with tabs.
Rejected. Each statement answers a different question and has a
different period semantics (balance sheet is as-of; the other two are
period ranges). Combining them forces a compromise date picker and a
longer page. Three routes with three date semantics is cleaner.

## Migration numbering

This ADR lands no migration. The three statements read journal_lines
and gl_accounts, both of which already exist (migrations 0004 and
0017). Permissions are code constants in rbac.py, not database rows.
Phase 5's migrations (0038_* onward) belong to the other Phase 5 ADRs:
reconciliation (ADR-0042), period close (ADR-0044), and bank GL codes
(ADR-0045). They should be numbered in the order those ADRs are accepted,
with 0038_partitions reserved for the monthly partitioning of
journal_lines (deferred from the original Phase 4 roadmap — see
ADR-0028 §Negative "The journal_lines table will grow quickly").
If a future decision to materialise statements is taken (Revisit criteria
below), that migration is added at the time that decision is made, not
now.

## Implementation snapshot

| File | Role |
|---|---|
| app/tenants/reports/__init__.py | Module init |
| app/tenants/reports/blueprint.py | Blueprint registration |
| app/tenants/reports/routes.py | Three HTML routes + CSV dispatch |
| app/tenants/reports/forms.py | ReportPeriodForm (start, end) and ReportAsOfForm (as_of) |
| app/tenants/reports/permissions.py | report.view, report.export |
| app/tenants/reports/classification.py | CASH_ACCOUNTS, CASH_FLOW_CATEGORY, ACCOUNT_SECTION |
| app/tenants/reports/services/period.py | ReportPeriod dataclass; prior-period / prior-year-end resolution |
| app/tenants/reports/services/income_statement_service.py | IncomeStatementService.compute() |
| app/tenants/reports/services/balance_sheet_service.py | BalanceSheetService.compute() |
| app/tenants/reports/services/cash_flow_service.py | CashFlowService.compute() |
| app/tenants/reports/templates/reports/index.html | Landing page |
| app/tenants/reports/templates/reports/income_statement.html |  |
| app/tenants/reports/templates/reports/balance_sheet.html |  |
| app/tenants/reports/templates/reports/cash_flow.html |  |
| app/tenants/reports/templates/reports/_period_picker.html | Shared form |
| app/tenants/reports/templates/reports/_csv_macros.html | CSV rendering helpers |
| app/core/security/rbac.py | _PHASE5_REPORTS_PERMISSIONS constant; four roles |
| app/core/templates/layouts/base.html | "Reports" sidebar section, gated on report.view |
| tests/unit/test_income_statement_service.py | Math; subtotals; net income; comparative |
| tests/unit/test_balance_sheet_service.py | Math; A = L + E assertion; comparative |
| tests/unit/test_cash_flow_service.py | Math; classification; reconciliation assertion |
| tests/integration/test_reports_http.py | Routes render; permissions enforced; CSV export |
| tests/integration/test_reports_balance.py | Exit criterion: BS balances after every Phase 3 & 4 operation |
The three services, in outline
```python
# income_statement_service.py
class IncomeStatementService:
    @classmethod
    def compute(cls, period: ReportPeriod, comparative: ReportPeriod | None) -> IncomeStatement:
current = cls._compute_one(period)
prior = cls._compute_one(comparative) if comparative else None
return IncomeStatement(current=current, prior=prior)
    @classmethod
    def _compute_one(cls, period: ReportPeriod) -> _StatementColumn:
# Single aggregate query, grouped by account_id, filtered by tenant and date
rows = cls._sum_by_account(period)
return _StatementColumn.from_rows(rows)   # sections + subtotals + net income
The IncomeStatement dataclass carries the two columns and the section
structure; the template renders it; the CSV presenter renders the same
object.
```

The other two services follow the same shape. The balance sheet service
additionally asserts the accounting equation. The cash flow service
additionally asserts cash reconciliation and classifies every cash line
by source_kind.
The exit-criterion test
tests/integration/test_reports_balance.py::test_balance_sheet_balances_after_every_operation
runs the same battery of movements as
test_balanced_after_every_loan_operation and
test_balanced_after_every_operation, then calls
BalanceSheetService.compute(as_of=today) and asserts:
```python
assert bs.total_assets == bs.total_liabilities + bs.total_equity
assert cash_flow.net_change_in_cash == ending_cash - beginning_cash
```

Both assertions are also internal invariants of the services; the test is
the exit criterion, the invariants are the safety net.

## Revisit criteria

This decision should be revisited if:
A real tenant requires PDF. The deferred server-side PDF pipeline
    (Phase 9) is the default answer. If a tenant needs it before Phase 9,
    a small ADR introduces a single-report PDF endpoint with no reuse.
Unlikely; the audit-pressure case is UMRA returns, which are Phase 9's
    territory.
Balance sheet rendering exceeds ~500 ms. For a tenant with millions
    of journal_lines rows, the aggregate becomes non-trivial. A
    materialised monthly summary (or the monthly partitioning from
    0038_partitions) is the fix. Not needed at Phase 5 volumes.
A tenant requires a fiscal year other than calendar. ADR-0044
    introduces accounting_periods; ADR-0041's comparative logic reads
    its fiscal-year boundary from there at that point. The interface
    between the two ADRs is ReportPeriod; ADR-0044's job is to populate
    it.
The journal.adjustment classification is contested. If a tenant
    posts a manual adjustment that should land in financing or investing,
    a follow-up ADR introduces journal.adjustment.<category> subtypes.
The stub in D6 is honest and clearly labelled.
A regulator mandates a specific statement layout. UMRA's return
    format is Phase 9's concern. If a regulator specifies a different
    statement layout before Phase 9, the service layer is unchanged (the
    computation is correct); only the presenter changes.
Direct-method cash flow is contested. Some auditors prefer
    indirect. An ADR to add the indirect method alongside would reuse
    the same classification constant with a different presenter. Not
    on the roadmap.
None of these is on the Phase 5 roadmap.

## Post-implementation notes

**Shipped 2026-10-19**, tagged `v0.15.1-phase5-part1`. 54 tests added
(39 unit + 15 integration). Full suite at Part 1 close: 1424 passed,
1 skipped. Migration head moved from `0037_loans_provisioning` to
`0038_fix_gl_account_types`.

### What landed as designed

The three statements (HTML + CSV), section structure and subtotals,
direct-method cash flow, `report.view` / `report.export` permission
split, comparative periods, empty-period-valid, and CSV column layout
all shipped per §D1–§D12. The exit criterion
`test_balance_sheet_balances_after_every_operation` and the cash-flow
reconciliation assertion in `test_cash_flow_service.py` are green.

### Deviations from the plan

- **`ACCOUNT_SECTION` split into two constants.** The plan's
  `classification.py` sketch named one constant. Shipped:
  `INCOME_STATEMENT_SECTIONS`, `BALANCE_SHEET_SECTIONS`, and
  `CASH_FLOW_LABELS`. Two section constants because IS and BS have
  different shapes (IS has non-account subtotals; BS has contra-line
  handling). `CASH_FLOW_LABELS` was not in the plan — it names each
  `source_kind` for display; without it, the cash flow statement
  rendered `savings.deposit` raw instead of "Savings deposits".
- **`_csv_macros.html` not shipped.** The plan named a Jinja macro
  file for CSV rendering. The implementation renders CSV via a route
  helper iterating the same service dataclass the HTML template renders.
  §D11's no-drift guarantee holds either way; a macro file would have
  been a second rendering path against the same object.
- **`@permission_required` decorator does not exist.** §D9's code
  sketch shows `@permission_required("report.view")`. The codebase's
  RBAC layer exposes `has_permission(user, permission)`, called inline
  inside the route handler or `before_request`. The permission names
  and role assignments in §D9 are authoritative; the decorator shape
  is not.
- **Migration numbering.** §Migration-numbering forecast
  `0038_partitions` as the deferred partitioning migration. That
  number was claimed by `0038_fix_gl_account_types` — a Phase 4 seed-bug
  fix that Part 1's balance sheet guard surfaced (three `gl_accounts`
  rows had wrong `type` values: `1090 ASSET`→`asset`,
  `2050 LIABILITY`→`liability`, `5060 EXPENSE`→`income`; the `5060`
  case had silently excluded Loan Recoveries from the income statement
  since Phase 4). Phase 5's other migrations — `0039_bank_reconciliation`,
  `0040_journal_adjustments`, `0041_journal_adjustment_lines` — are
  Parts 2 and 3 work. Partitioning, when reinstated, becomes
  `0044_partitions` or later.
- **`journal.adjustment` stub not replaced.** §Negative-consequences
  forecast that ADR-0043 would replace the flat `journal.adjustment`
  kind with three subtypes (`operating` / `financing` / `correcting`).
  ADR-0043 as shipped did not: one flat kind remains, classified
  `operating` in `CASH_FLOW_CATEGORY`. A manual adjustment that
  touches a non-operating account (share capital, retained earnings)
  is still classified as operating cash flow. Reintroducing the
  subtypes is a two-line change to `KNOWN_SOURCE_KINDS` and
  `CASH_FLOW_CATEGORY` if a real tenant requires the distinction.

## References

    ADR-0028 — GL posting timing and schema placement (the journal these statements read)
    ADR-0037 — Loan GL posting map (source_kind values, KNOWN_SOURCE_KINDS)
    ADR-0039 — Bank accounts and integration interfaces (the bank_accounts schema Phase 5 reconciles)
    docs/21_development_phases.md — Phase 5 scope
    docs/phase4_complete.md §20 Appendix E — Phase 5 handoff
    docs/phase3_state.md §5 — Known gaps
    app/tenants/accounting/services/gl_service.py — KNOWN_SOURCE_KINDS, post(), reverse()
    app/tenants/accounting/services/trial_balance_service.py — the read pattern these services mirror
    app/tenants/accounting/templates/accounting/trial_balance.html — the reporting template pattern
    app/core/tenancy/provisioning.py — DEFAULT_GL_ACCOUNTS
    app/core/security/rbac.py — the report.* wildcard this ADR activates
