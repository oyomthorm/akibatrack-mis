# UMRA SACCO regulatory returns -- source transcription

**Status:** ADR-0046 D5 gate satisfied (2026-11-02).

**Source:** The Tier 4 Microfinance and Money Lenders (SACCO)
Regulations, 2020. Statutory Instrument No. 51 of 2020. Uganda Gazette
No. 18, Volume CXIII, dated 20 March 2020. Printed by UPPC, Entebbe,
by Order of the Government.

**Regulator:** Uganda Microfinance Regulatory Authority (UMRA),
established under section 6 of the Tier 4 Microfinance Institutions and
Money Lenders Act, 2016 (Act 18 of 2016).

**Governs:** SACCOs, i.e. registered societies licensed under section
40 of the Act.

**Does NOT govern:** Non-deposit-taking microfinance institutions
(NDMFIs), money lenders, or digital credit providers. Those are
governed by other instruments. The Digital Lending Guidelines Vol. 1
(January 2024) covers digital credit providers and contains no return
schedule.

**Effective date:** `effective_from` in
`ops/scripts/seed_return_definitions.py` is set to `2020-03-20` (the
gazette publication date). Page 6 prints "made this 20th day of
January, 2020", which is the Minister's signing date; statutory
instruments take effect on gazetting unless otherwise stated. See
ambiguity A9.

**Warning for future contributors.** The "Forms 1-7" schedule
circulating in vendor docs and consultancy blogs is the KENYAN SASRA
template, not UMRA. The Forms 1-7 referred to in this file are
Schedule 4 of the Ugandan S.I. 51 of 2020 and are distinct. Do not
conflate.

See `docs/adr/0046-regulatory-returns.md` D5 for the gate rationale.

---

## 1. Return catalogue

The Regulations impose 10 distinct returns. Three have a numbered Form
in Schedule 4; seven are specified by regulation text only. All are
seeded in `ops/scripts/seed_return_definitions.py:SEED_ROWS`.

| # | Code | Gazette ref | Form | Cadence | Due |
|---|---|---|---|---|---|
| 1 | `sacco.risk_classification` | Reg. 45; Reg. 53(1)(c) | Form 1 | quarterly | 15th of month after quarter end |
| 2 | `sacco.investment` | Reg. 51; Reg. 53(1)(d) | Form 2 | quarterly | 15th of month after quarter end |
| 3 | `sacco.capital_adequacy` | Reg. 52(1) | Form 3 | monthly | 15th of following month |
| 4 | `sacco.liquidity` | Reg. 30(1); Reg. 52(1) | Form 4 | monthly | 15th of following month |
| 5 | `sacco.balance_sheet` | Reg. 53(1)(a) | Form 5 | quarterly | 15th of month after quarter end |
| 6 | `sacco.income_statement` | Reg. 53(1)(b) | Form 6 | quarterly | 15th of month after quarter end |
| 7 | `sacco.other_disclosures` | Reg. 53(1)(e); Reg. 56 | Form 7 | quarterly | 15th of month after quarter end |
| 8 | `sacco.savings_statement` | Reg. 34(5) | none prescribed | monthly | 15th of following month |
| 9 | `sacco.equity_return` | Reg. 28(1) | none prescribed | quarterly | 15th of month after quarter end |
| 10 | `sacco.annual_financials` | Reg. 54 | none prescribed | annual | 5 months after FY end |

**Penalties for late filing (as printed):**
- Monthly returns (3, 4): 25 currency points + 10 per subsequent
  working day (Reg. 52(3)).
- Quarterly returns (1, 2, 5, 6, 7): 20 currency points + 10 per
  subsequent working day (Reg. 53(4)).
- Annual returns (10): 20 currency points + 10 per subsequent working
  day (Reg. 54(3)).

---

## 2. Source text (regulatory excerpts)

Field-level transcriptions are added per form as its generator is
scheduled (section 4). The excerpts below are sufficient to identify
each return and its top-level structure.

### Return 1 -- Risk classification of assets and provisioning (Form 1)

**Reg. 45.** "(1) A SACCO shall submit to the Authority a return on
the risk classification of assets and provisioning at the end of every
quarter before the 15th day of the following month. (2) The return
shall be in Form 1 set out in Schedule 4."

**Form 1 structure (Schedule 4, gazette p. 55):**
- Header: name of SACCO, CS No., financial year, start date, end date
- Section "PORTFOLIO AGEING REPORT", columns:
  - No., Classification, No of A/Cs, Outstanding Loan Portfolio (UGX),
    Required Provision, Required Provision Amount (UGX)
- Rows (unrescheduled):
  - 1 Performing (1%)
  - 2 Watch (5%)
  - 3 Substandard (25%)
  - 4 Doubtful (50%)
  - 5 Loss (100%)
  - Sub Total
- Rows (Rescheduling or Regional Loans, same five classifications + Sub Total)
- GRAND TOTAL

**Classification thresholds (Reg. 40(2)):**
- Performing: per contractual terms
- Watch: 1-60 days overdue, or one installment outstanding
- Substandard: 60-90 days overdue, or two to six installments outstanding
- Doubtful: 90-180 days overdue, or four to six installments outstanding
- Loss: more than 180 days overdue, or more than six installments outstanding

**Provisioning percentages (Reg. 42(1)):** Performing 1%, Watch 5%,
Substandard 25%, Doubtful 50%, Loss 100%.

**Reclassification rule (Reg. 40(3)):** requires six months or six
installments of sustained performance; a loan may be reclassified no
more than twice in its life cycle.

**Interest in suspense (Reg. 41(1)):** interest on substandard,
doubtful, and loss loans shall be suspended and included in
provisioning.

### Return 2 -- Investment return (Form 2)

**Reg. 51.** "A SACCO shall submit to the Authority a return on its
investments at the end of every quarter before the 15th day of the
following month as set out in Form 2 in Schedule 4."

**Form 2 top-level sections (Schedule 4, p. 57):**
- 1.x: Core capital, total assets, total deposits, non-earning assets,
  financial assets, land and building
- 2.1: Land and building to total asset ratio -- 15.0% maximum without
  prior approval
- 3.0: Financial investment to core capital ratio
- 3.1: Maximum financial investments in non-government securities to
  core capital -- 40% per Reg. 50(4)
- 3.2: Excess / (Deficiency)

**Note:** the OCR of page 57 shows "10.0%" on line 3.1 but Reg. 50(4)
says 40% of core capital. Reg. 50(4) is authoritative; the form print
is an error (see A10 below).

### Return 3 -- Capital adequacy return (Form 3)

**Reg. 52(1).** "... monthly returns on capital adequacy and liquidity
statement in forms 3 and 4 ... within 15 days of the end of the month
..."

**Form 3 top-level sections (Schedule 4, p. 59):**
- 1.1 Core capital composition: share capital, statutory reserves,
  retained earnings / accumulated losses, 50% of current-year net
  surplus after tax, capital grants, general reserves, other reserves,
  less deductions
- 1.1.13 Institutional capital (= core capital less share capital)
- 2.x On-balance sheet assets (cash, government securities, deposits,
  loans and advances, investments, property and equipment, other)
- 3 Off-balance sheet assets
- 4 Capital ratio calculations; minimum core capital to assets ratio
  10.0% (Reg. 27(2))

### Return 4 -- Liquidity statement return (Form 4)

**Reg. 30(1).** "A SACCO shall submit to the Authority a liquidity
statement return at the end of every month in any case not later than
the fifteenth day of the following month."

**Form 4 top-level sections (Schedule 4, p. 61):**
- 1 Notes and coins (local + foreign)
- 2 Bank balances (less time deposits > 90 days, overdrafts)
- 3 Balances with other financial institutions (less inter-SACCO and
  inter-institution balances due)
- 4 Government securities (T-Bills, T-Bonds)
- 5 Net liquid asset (1-4)
- 6 Deposit balances (with deductions)
- 7 Other liabilities (matured + maturing within 91 days)
- 8 Liquidity ratio (5 / 8.2) with minimum 15.0% (Reg. 29(3))

**Liquidity ratio formula (Reg. 29(4)):** liquid assets less
liabilities due in 30 days or less, divided by total savings deposits.

**Liquid assets composition (Reg. 29(6)):** notes and coins; balances
at FIA-2004 / MDI-2003 institutions; treasury bills; SACCO deposits
with maturity 90 days or less; other as prescribed.

### Return 5 -- Statement of financial position (Form 5)

**Reg. 53(1)(a).** quarterly return on statement of financial position.

**Form 5 top-level sections (Schedule 4, pp. 63-64):**
- ASSETS: cash and cash equivalents; prepayments and securities;
  financial investments; net loan portfolio (gross less allowance);
  accounts receivables; property and equipment; other assets
- LIABILITIES: saving deposits; short term deposits; non-withdrawable
  deposits; tax payable; external borrowings; other liabilities
- EQUITY: share capital; grants and donations; retained earnings;
  other equity accounts (statutory reserves, revaluation, proposed
  dividends)

### Return 6 -- Statement of comprehensive income (Form 6)

**Reg. 53(1)(b).** quarterly return on statement of comprehensive
income.

**Form 6 top-level sections (Schedule 4, pp. 66-67):**
- Financial income from loan portfolio (interest + fees)
- Financial income from investment (government securities, deposits,
  other)
- Financial expense (funding liabilities, deposit interest, external
  borrowing cost, dividend)
- Net financial expense
- Allowance for loan losses (provision + recoveries)
- Operating expenses (personal, governance, marketing, depreciation,
  administration)
- Net operating income; non-operating items; taxes; donations

### Return 7 -- Other disclosures (Form 7)

**Reg. 53(1)(e); Reg. 56.** quarterly disclosure return.

**Form 7 top-level sections (Schedule 4, pp. 69-70):**
- 1 Non-performing loans and advances
- 2 Insider loans and advances
- 3 Off-balance sheet items (guarantees, contingent liabilities)
- 4 Capital strength (core capital / total assets, institutional
  capital / total assets, core capital / deposit liabilities)
- 5 Liquidity (ratio vs 15%)
- 6 Investments (land / total assets, financial investments / total
  assets)

### Return 8 -- Statement of savings return

**Reg. 34(5).** "A SACCO shall submit to the Authority a statement of
savings return on its withdrawable and non-withdrawable savings at the
end of every month in any case not later than the fifteenth day of the
following month."

No prescribed form. See A3.

### Return 9 -- Quarter return on equity

**Reg. 28(1).** "A SACCO shall, not later than the 15th day of the
month following the month to which the return applies, submit to the
Authority a quarter return on equity."

No prescribed form. See A2 and A8.

### Return 10 -- Annual return

**Reg. 54(1)-(2).** "A SACCO shall submit to the Authority an annual
return prepared in line with International Financial Reporting
Standards." Contents: audited statement of financial position; audited
statement of comprehensive income; statement of responsibility of the
committee members; auditors opinion; audited statistical information;
statement of cash flows; statement of changes in equity; disclosure of
material amounts; any other information as the Authority may deem fit.

Due within five months of the end of the financial year (Reg. 54(2)).
No prescribed form.

---

## 3. Ambiguities (do not silently paper over)

### A1. Schedule 4 TOC lists "Form 8 - Other disclosures" but only 7 forms exist

Page 5 (Arrangement) lists Forms 1 through 7 and then a "Form 8 -
Other disclosures" line. The body contains only Forms 1-7 (pages 55
to 71). Form 7 itself is titled "Other Disclosures". Most likely a
gazette erratum (duplicate TOC line, or a form dropped in
typesetting). Not seeded. If UMRA later publishes a Form 8, add it
then.

### A2. Reg. 28 (equity return) has no prescribed form

Reg. 28(1) is unambiguous that a "quarter return on equity" must be
submitted, but no form is supplied. Possibly intended to be the
equity block of Form 3 (capital adequacy), but the text does not say
so. Seeded as a separate return with a "no prescribed form" comment.
No generator should be written for this return until the form is
confirmed with UMRA.

### A3. Reg. 34(5) (savings statement) has no prescribed form

Same shape as A2. Obligation clear; field list unknown. Do not write
a generator until the form is confirmed.

**Amendment (2026-11-03):** Return 8 is generatable now under a SACCO-defined body (`period_end`, `withdrawable_total`, `non_withdrawable_total`, optional member/cohort breakdowns). The "do not write a generator" instruction above applies to Returns 9 and 10, not 8. See ADR-0046 section Amendments, 2026-11-03 entry.

### A4. Reg. 2 "core capital" definition does not match Form 3

Reg. 2 defines core capital as "shareholders' equity in the form of
issued and fully paid up shares including retained earnings approved
by the Authority". Form 3 (p. 59) composes core capital from share
capital + statutory reserves + retained earnings + 50% current-year
net surplus + capital grants + general reserves + other reserves, less
deductions. The form composition is broader than the definition.
Seeded as-is; reconciling the composition against Reg. 2 is a
generator-time concern.

**Resolution (2026-11-02):** Generator follows the Form 3 composition,
not the Reg. 2 definition. Reasoning (full argument in
`sacco_capital_adequacy.py` module docstring): (1) Form 3 is the
operative filing instrument -- UMRA reads line 1.1.12 of what the
SACCO submits, so matching the form is the safer default. (2) Reg. 2's
"approved by the Authority" phrase qualifies WHICH retained earnings
count, not WHETHER current-year surplus counts -- distinct questions,
and Form 3 answers the second. (3) The 50 percent haircut on
current-year surplus is standard prudential prudence (unaudited
surplus may reverse before external audit). (4) CONSISTENCY: Form 2
(line 1.1) uses the same 50 percent haircut; both filings appear on
the same quarterly submission, so their core-capital figures must
agree. The `_CURRENT_SURPLUS_HAIRCUT` constant lives in
`sacco_capital_adequacy.py` and `sacco_investment.py`; a clarifying
UMRA circular reading Reg. 2 differently changes it in both places,
not a design rebuild.

### A5. Form 6 section 1 titled "Financial position"

Form 6 (statement of comprehensive income) has a section 1 heading
"Financial position", which logically belongs in Form 5. Almost
certainly an OCR or print typo. Seeded as-printed; the generator must
interpret or ignore.

### A6. Form 6 has duplicate section 3.1 and "Government Expenses"

Two consecutive lines share number "3.1", and "7.2 Government
Expenses" almost certainly reads "Governance Expenses". Both are
form-level typos. Seeded as-printed; the generator must resolve.

### A7. Form 7 sections 6.3 and 6.5 have self-referential cross-refs

"6.3 Excess/(Deficiency) (6.1-6.3)" is self-referential; likely
should be (6.1-6.2). "6.5" appears twice as both a "Minimum Statutory
Ratio" line and an "Excess/(Deficiency)" line. Seeded as-printed; the
generator must resolve.

### A8. Reg. 28(1) quarterly vs monthly ambiguity

"Quarter return on equity ... not later than the 15th day of the
month following the month to which the return applies". The phrase
"quarter return" suggests quarterly; "month following the month"
reads as if the return period were monthly. Seeded as quarterly;
reclassify once UMRA clarifies. Tracked.

### A9. Effective date: 20 Jan vs 20 Mar 2020

Page 6: "made this 20th day of January, 2020". Page 2: gazette dated
20 March 2020. Statutory instruments commence upon gazetting unless
otherwise stated. `effective_from` set to 2020-03-20.

### A10. Form 2 line 3.1 shows "10.0%" but Reg. 50(4) says 40%

Reg. 50(4): "A SACCO shall not make financial investments in
non-government securities in excess of forty percent of its core
capital or five percent of its total deposits liabilities." Form 2
line 3.1 prints "10.0%". The regulation is authoritative; the form
print is an error. Noted for the Form 2 generator.

### A15. Form 7 line 4.7 (institutional capital 8%) has no matching regulation

Form 7 line 4.7 prints an 8 percent threshold for "Institutional
Capital (Core less Share Capital)". Reg. 19(2)(b) describes a 2
percent threshold, but as a TAKEOVER TRIGGER -- an intervention floor,
not a prudential minimum. These are different concepts; the 8 percent
figure appears nowhere in S.I. 51. Resolution: use 8.00 per form
print. UMRA evaluates filings against its own form, so matching the
print is the safer default. Any clarification should amend the
constant in `sacco_other_disclosures.py` AND this entry.

### A16. Form 7 line 4.10 (minimum statutory reserve 8%) has no matching regulation

Form 7 line 4.10 prints an 8 percent threshold for "Minimum Statutory
Reserve" with no matching regulation. Most plausibly the same concept
as Form 3 line 4.5 (core_capital / deposit_liabilities minimum),
applied to a different base. Resolution: follow form print; report
4.9 (ratio), 4.10 (8 percent threshold), 4.11 (excess). No regulatory
basis found in S.I. 51. If a clarifying circular is issued, amend both
the constant and this entry.

### A17. Form 7 section 6 conflicts with Form 2

Form 7 section 6 re-presents Form 2's investment ratios but flips
direction, changes denominator, and omits a threshold:

  - Form 2 line 2.1: land-to-assets MAX 15 percent ("unless approved").
  - Form 7 line 6.2: land-to-assets MIN 5 percent.

  - Form 2 line 3.0: financial-investments-to-core MAX 40 percent.
  - Form 7 line 6.4: financial-investments-to-ASSETS (different
    denominator; no threshold given).

Resolution: follow Form 2. Form 7's generator emits 6.1 = Form 2's
line 2.1 ratio; 6.2 = 15.00 (Form 2's max, re-labelled as the
operative threshold); 6.3 = 6.1 - 6.2. Line 6.4 is a new ratio
(financial_assets / total_assets) with 6.5 = 40.00 as the implicit
threshold borrowed from Form 2's line 3.1; 6.6 = 6.4 - 6.5. Form 7's
printed 6.5 duplicate and its self-referential 6.3 cross-ref are
print errors. Documented in `sacco_other_disclosures.py` module
docstring.

---

## 4. Field-level transcription status

**Complete for this file:**
- Source citation, regulator, effective date, warning about Kenyan
  SASRA templates
- Return catalogue (10 entries) with cadence, form reference, and
  due date
- Top-level structure of Forms 1-7
- Full classification and provisioning tables for Form 1 (Regs. 40,
  42)
- Ambiguities A1-A10, A15-A17 with page and regulation references

**Deferred (per-form, added when that form's generator is scheduled):**
- Full field-level transcription with types, validations, and
  cross-form reconciliation rules for Forms 2-7
- The Regulation 55 fee schedule (Schedule 3: application, licence,
  branch)
- Field list for the three no-form returns (Reg. 28 equity, Reg. 34(5)
  savings, Reg. 54 annual)

Each generator commit should append its form's full field-level
transcription to this file under section 2, so this file becomes the
single source of truth across Phase 9 Part 1b.

**Status (2026-11-03):** All seven Schedule 4 generators shipped
2026-11-02. The per-form section-2 transcription backfill did not
ship with them; field-level reasoning lives in the generator module
docstrings (`sacco_*.py` in `app/tenants/regulatory/returns/`) as
interim source of truth. Backfill remains deferred. When UMRA
publishes a clarifying circular that changes a form's composition,
amend the docstring and the corresponding ambiguity entry above
together.