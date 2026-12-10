# Moneylender Returns -- Source of Truth (ADR-0053 D8)

**Status:** Verified 2026-11-07 for Phase 10.5a.

**Gate purpose.** Mirrors ADR-0046 D5's pattern for SACCO returns:
`seed_return_definitions.py` refuses to seed moneylender rows unless
this document exists. The presence of this file is the runtime-checkable
proof that the moneylender return catalogue was extracted from a real
regulatory source rather than invented.

**Primary sources** (held by compliance, not checked into this repo):

- Uganda Tier 4 Microfinance Institutions and Money Lenders Act, 2016
  (Cap 273 as amended) -- statutory obligation and cadence.
- FIA licence renewal package for moneylenders -- field and body
  specification. Includes `Declaration-form-LOAN-PRODUCTS-AND-RATES.pdf`,
  portfolio summary section, income section, write-offs section.
- Uganda Moneylenders Act (Cap 273, older instrument, subsidiary to
  the Tier 4 act).

PDFs are held in the shared compliance drive (see handoff section 8,
debt register). They contain licence-holder names and reference numbers
-- PII-bearing, so they are deliberately not committed. The extracted
return catalogue (this document) is what the seed gate needs.

**Where the extraction lives in ADR.** ADR-0053 D8 contains the
summary table used to derive this catalogue. This document does not
re-transcribe the ADR -- it records the codes and the fact of
verification, not the line-by-line field spec.

**effective_from assumption.** All four rows seed with
`effective_from = date(2020, 3, 20)`, matching the SACCO rows'
baseline. This is a pragmatic choice (unified regulatory-era start).
If a moneylender-specific effective date applies (e.g. the original
Tier 4 act's 2016 commencement), R6 should revise this in one pass.

## The four moneylender returns

| Code | Name | Cadence | Filing window |
|---|---|---|---|
| `ml.loan_products_rates` | Loan products and rates declaration | annual | 150 days |
| `ml.portfolio_summary` | Portfolio summary | monthly | 15 days |
| `ml.interest_income` | Interest income statement | monthly | 15 days |
| `ml.write_offs` | Write-offs and recoveries | quarterly | 15 days |

### `ml.loan_products_rates` (annual, period end 31 Dec)

Declares active loan products and their rates as of period end. Body
fields: product code, name, interest method, monthly rate, min/max
amount, min/max term, penalty rate per day, fee schedule.

### `ml.portfolio_summary` (monthly, period end = last day of month)

Gross loan book, NPL balance and percentage, provision balance,
collateral value, collateral coverage percentage, active loans count.

### `ml.interest_income` (monthly, period end = last day of month)

Period-activity income: gross interest (GL 4000), fees and charges
(GL 4010), penalty income (GL 4020), total.

### `ml.write_offs` (quarterly, period end = last day of quarter)

Loans written off in the period (from `Loan.written_off_at`), total
written off, recoveries in the period (from GL 5060 Loan Recoveries).

## What this document is NOT

- NOT a legal citation transcription. It is a runtime gate. A full
  transcription with statutory section numbers is a compliance deliverable
  that supersedes this doc when it lands; the seed gate will then cite
  that document instead.
- NOT the FIA schedule. The FIA does not publish a moneylender return
  schedule as cleanly as UMRA publishes S.I. 51/2020 Schedule 4. The
  set above is what the uploaded renewal forms imply.

## Verification status

The four return names, cadences, and body shapes are consistent with:

- ADR-0053 D8's summary table.
- The uploaded FIA licence renewal package (extracted text on file
  with compliance; the PDF itself is PII-bearing and not in the repo).
- Uganda Tier 4 Microfinance Institutions and Money Lenders Act, 2016.

Any future regulator-published schedule that conflicts with this set
supersedes it via ADR-0053 R6 or later; `MONEYLENDER_SEED_ROWS` in
`ops/scripts/seed_return_definitions.py` would then be revised and
version-bumped per D4's append-only rule.