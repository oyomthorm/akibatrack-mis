> **HISTORICAL — Money-lender edition context, not applicable to Akibatrack-MIS**
>
> This document describes the Money-lender edition of the origin product.
> Removed in commit `8818753` (Phase D s1). This fork retains the Group
> (VSLA / Akiba) edition only.

# Lender Edition — Working Note

**Status:** Consideration. Not a decision, not a commitment.
**Created:** Phase 3 Part 2 planning.
**Revisited:** Phase 4 (Loans, v0.14.0) shipped 2026-10-18 with the door kept open per this note:
- `loan_product_fees` table (ADR-0037) — fees are first-class, not bolted onto interest.
- `loan_products.schedule_frequency` supports `daily`/`weekly`/`monthly`/`bullet`.
- Edition-aware GL defaults landed in Phase 5 (`_seed_default_*` fix, 2026-10-23).

No ADR was ever written for the `lender` edition; the consideration remains open. Revisit only if a signed lender expresses interest (see "Recommended sequencing" below).

---

## Purpose

The platform is built for SACCOs and informal savings groups.
During Phase 3 planning the question arose: can it also serve
small money lenders — low-scale microfinance institutions that
lend to individuals and small businesses on short cycles?

This note captures the analysis so that Phase 4 (Loans) can be
designed with a both-editions view from day one. It is not an ADR.
No decision has been made. The purpose is to prevent a default
choice that would make a future lender edition expensive.

---

## What already fits

Almost everything. A lender is structurally a tenant with a
narrower business. The platform does not assume a cooperative.

- **Multi-tenancy.** A lender is a tenant. `tenants.edition`
  already accepts `sacco`, `group`, `hybrid`. Adding `lender` is a
  one-line change.
- **Members table.** A lender's customer has the same structural
  needs as a SACCO member: name, NIN, phone, DOB, address, next
  of kin, documents, KYC state. The schema is universal. Only the
  display label differs.
- **The GL.** `journal_entries` and `journal_lines` do not care
  what kind of tenant posts to them. Only the posting rules
  differ.
- **Audit, documents, branches, users, roles, feature flags,
  trial balance.** All reusable as-is.

---

## The gaps

Four, in order of cost.

### 1. Loan products with multiple fee slots

A SACCO charges interest and occasionally a penalty. A money
lender charges interest *plus* a processing fee, an insurance
fee, an SMS fee, and a late fee, each computed differently and
disclosed separately on the loan agreement.

The Phase 4 `loan_products` schema must not assume a single
`interest_rate` column and nothing else. It needs a place to
attach per-product fee definitions, each with its own basis
(percentage of principal, fixed amount, per-instalment) and its
own timing (upfront, deducted at disbursement, accrued).

**This is the one decision to make consciously in Phase 4.**

### 2. Short-cycle amortisation

SACCO loans are 12–24 months, repaid monthly. Lender loans are
7, 14, or 30 days, repaid weekly, daily, or in a single bullet.

The Phase 4 amortisation engine should support daily, weekly,
and bullet schedules from day one. Retrofitting a monthly-only
engine later is not hard, but it is more expensive than starting
with the generality.

### 3. Mobile money disbursement

The Phase 7 roadmap covers MTN and Airtel MoMo *collections* —
money coming in. A lender's primary channel is *disbursement* —
money going out.

Outbound disbursement is currently scheduled for v1.1 in the
post-GA roadmap. If a lender is a real target, outbound moves
into Phase 7 alongside collections.

### 4. Edition-aware defaults

`DEFAULT_GL_ACCOUNTS` in `app/core/tenancy/provisioning.py` is
one list. A lender's chart is smaller and differently shaped.
The list should become edition-aware when Phase 4 begins:

    def _gl_accounts_for(edition: str) -> list[tuple]:
        if edition == "lender":
            return [...]
        return DEFAULT_GL_ACCOUNTS

Small change. Worth doing when Phase 4 starts, not before.

---

## Vocabulary

A SACCO has *members* who *own* the institution. A lender has
*customers* who *borrow*. Using "member" throughout the UI for a
lender is wrong.

The fix is a per-tenant vocabulary map read by templates:

    TenantConfig.settings.vocabulary = {
        "member": "Customer",
        "member_plural": "Customers",
        "shares": None,     # hidden
        "savings": "Deposits" or None
    }

No schema change. No migration. Roughly a day's work per module
when the first lender tenant appears.

---

## Recommended sequencing

**Now through Phase 3 close:** no work. Keep the door open.

**Phase 4 kickoff:** two conscious decisions.

1. **Loan products are edition-agnostic.** The `loan_products`,
   `loans`, `loan_schedules`, and `loan_repayments` schema
   supports SACCO and lender cases with the same tables. Fees
   are a first-class concept. An ADR records the decision.

2. **Amortisation cadence is generic.** The engine supports
   monthly, weekly, daily, and bullet schedules. Phase 4
   implements whatever is needed for SACCOs; the interface
   does not assume monthly.

**Phase 7 planning:** outbound MoMo moves into scope if a
lender is a real target.

**When a lender expresses interest:** add `edition = 'lender'`,
the vocabulary mapping, and a lender chart of accounts. Three
to four weeks of work on top of the core product.

---

## The honest strategic view

Adding a lender edition roughly doubles the addressable market.
UMRA regulates both SACCOs and lenders, and the compliance
machinery built for SACCOs is a superset of what a lender needs.

But the platform has not launched. Doing lender work now would
delay Phases 3 through 8. The right move is to keep the door
open with the two cheap Phase 4 decisions above, and only build
when a signed customer is asking.

One signed lender is worth more than a speculative edition.

---

## References

- `docs/01_vision_scope.md` — market and editions
- `docs/21_development_phases.md` — Phase 4, Phase 7
- `docs/26_phase3_plan.md` — Phase 3 context
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0028 — GL posting timing (the ledger a lender would use)