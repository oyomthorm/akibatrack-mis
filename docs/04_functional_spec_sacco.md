> **HISTORICAL — SACCO edition context, not applicable to Akibatrack-MIS**
>
> This document describes the SACCO edition of the origin product
> (`sacco_mis@e121bd3`). This fork retains the Group (VSLA / Akiba) edition only.
> Refer to `docs/05_functional_spec_group.md` and `docs/adr/0047-group-edition.md`
> for the live spec.

# Functional Spec — SACCO Edition

Behavioural specification for the SACCO Edition of SACCO MIS. This
document describes *what* the product does from the perspective of a
SACCO staff member and a SACCO member. It is the reference for later
phases: schema (`docs/06_data_model.md`), routes, and ADRs all derive
from it.

**Status:** draft. Sections 3–12 (Members + KYC) are complete.
Sections 13–15 are complete or in progress; sections 16 onwards
are placeholders that will be filled by their respective phases.
The Loans section reflects Phase 4 Parts 1 and 2; Parts 3–10 will
extend it.

**Last updated:** Phase 4 Part 2 complete (2026-10-18).

---

## 1. Purpose and scope

SACCO MIS serves two market segments from one platform (see
`docs/01_vision_scope.md`):

- **SACCO Edition** — UMRA-regulated Tier-4 SACCOs with 100–5,000
  members. Formal accounting, KYC, IFRS 9 provisioning, regulatory
  returns.
- **Group Edition** — VSLAs, SILCs, ROSCAs, and table-banking
  groups with 10–50 members. Cycle-based, meeting-centric.

This document specifies the **SACCO Edition**. The Group Edition is
specified in `docs/05_functional_spec_group.md`.

Sections are added phase by phase. Each section is complete when the
phase that implements it is complete.

| Section | Topic | Phase | Status |
|---|---|---|---|
| 2 | Vocabulary | — | see `docs/03_domain_glossary.md` |
| 3 | Membership lifecycle | 2 | complete |
| 4 | Member numbering | 2 | complete |
| 5 | Member data fields | 2 | complete |
| 6 | KYC process | 2 | complete |
| 7 | Next of kin and beneficiaries | 2 | complete |
| 8 | Document management | 2 | complete |
| 9 | Search and lookup | 2 | complete |
| 10 | Bulk import | 2 | complete |
| 11 | Statements and cards | 2 | complete |
| 12 | Permissions | 2 | complete |
| 13 | Savings and shares | 3 | complete |
| 14 | Teller cash | 3 | complete |
| 15 | Loans | 4 | Parts 1–2 complete; Parts 3–10 pending |
| 16 | Accounting and reports | 5 | placeholder |
| 17 | Group workflows (cross-reference) | 6 | placeholder |
| 18 | Payments and notifications | 7 | placeholder |
| 19 | Member portal and USSD | 8 | placeholder |

Read `docs/03_domain_glossary.md` before this document. The
vocabulary is precise and this spec assumes it.

---

## 2. Vocabulary

The following terms appear throughout this document. They are defined
in full in `docs/03_domain_glossary.md`; the short forms are given
here for convenience.

| Term | Meaning |
|---|---|
| **Member** | A person who saves with, borrows from, and shares in the SACCO. Not a system user. |
| **User** | A SACCO staff member with a login. See `app/tenants/identity/`. |
| **KYC** | Know Your Customer. The identity-verification process a member completes before activation. |
| **NIN** | National Identification Number. The Uganda national ID number, format `CM`/`CF` + 12 characters. |
| **NIRA** | National Identification and Registration Authority. The Ugandan government body that issues NINs. |
| **Member number** | The human-readable identifier assigned to a member. Unique per tenant. |
| **Blind index** | A keyed hash of a sensitive value, stored alongside its ciphertext, allowing equality lookup without decryption. See ADR-0006. |
| **Loan product** | A template for a class of loans: interest method, rate, amount and term bounds, guarantor requirements, fees. |
| **Loan application** | A member's request to borrow. Moves through states from `draft` to `disbursed` (see 15.2). |
| **Guarantor** | A member who pledges part of their savings as collateral against another member's loan. |
| **Declining balance** | An interest method where interest is computed on the *outstanding* principal; the installment is level but the interest portion shrinks as principal is repaid. |
| **Flat interest** | An interest method where interest is computed on the *original* principal for the whole term; every installment has the same interest portion. |
| **Amortisation** | The process of paying off a loan through a schedule of installments that clear both principal and interest by maturity. |
| **Bullet schedule** | A repayment schedule in which the entire principal is repaid at maturity, with interest paid periodically (or also at maturity). |

---

## 3. Membership lifecycle

A member moves through a defined set of states. The states and the
transitions between them are the same for every tenant; a tenant
cannot add states, only skip KYC in bulk import if it chooses.

### 3.1 States

| State | Meaning |
|---|---|
| `draft` | A partial record. Created by bulk import when KYC data is missing. Cannot transact. |
| `pending_kyc` | The member record is complete but KYC is not. Cannot transact. |
| `active` | The member is verified and can save, borrow, and share. |
| `suspended` | Temporarily barred from transacting. Used for disciplinary action or a KYC review flag. |
| `exited` | The member has left the SACCO and settled their accounts. Cannot transact. |
| `deceased` | The member has died. Terminal. Beneficiary settlement applies. |

Only `active` members can transact. Every savings deposit, loan
application, and share purchase is refused for any other state.

### 3.2 Transitions

    draft ─────► pending_kyc ─────► active
                  ▲                   │
                  │                   ▼
                  └──── suspended ◄───┤
                                      │
                                      ▼
                                   exited

    any state ────────────────────► deceased

Rules:

- `draft → pending_kyc` requires the required KYC fields to be
  present (see section 6).
- `pending_kyc → active` requires KYC completion. In Phase 2, this
  means the required fields plus at least a `nin_card` document if
  the tenant's policy requires one.
- `active → suspended` requires a reason.
- `suspended → active` requires a reason and a reviewer.
- `active → exited` requires the member's accounts to be closed or
  settled. In Phase 2, no accounts exist yet, so the transition is
  always permitted by a manager.
- Any state → `deceased` requires a reason; a beneficiary settlement
  workflow is planned for Phase 11.

### 3.3 Soft delete

Members are never hard-deleted. A member in `draft` or `pending_kyc`
that was created in error can be soft-deleted by a manager. A member
in any other state can only be exited, not deleted. The audit log
records the soft delete; the row remains queryable by an auditor.

---

## 4. Member numbering

Every member has a `member_no`. It is the number the SACCO uses in
conversation, on paper, and in correspondence with the member. It is
not a database primary key and is not a UUID.

### 4.1 Format

    MBR-YYYY-NNNNNN

- `MBR` — literal prefix identifying a member number.
- `YYYY` — the four-digit year of registration.
- `NNNNNN` — a zero-padded six-digit sequence, reset each year.

Examples:

    MBR-2026-000001
    MBR-2026-000042
    MBR-2027-000001

### 4.2 Properties

- **Unique per tenant.** Two tenants may each have `MBR-2026-000001`.
- **Sequential within a tenant and a year.** The next number is one
  greater than the last, unless a conflict occurs (see 4.4).
- **Immutable.** Once assigned, a member number never changes, even
  if the member is renamed or the member record is edited.
- **Never reused.** A soft-deleted member's number stays reserved.

### 4.3 Rationale

Mirrors the invoice-numbering decision in ADR-0014. A per-tenant,
per-year, human-readable sequence:

- Is short enough to say aloud or write by hand.
- Sorts correctly as a string, so lists are naturally chronological.
- Does not leak how many members another tenant has.
- Aligns with how SACCO staff already think about "the 2026 intake".

### 4.4 Concurrency

Two concurrent registrations can read the same last number. The
unique constraint on `(tenant_id, member_no)` catches this. The
service retries on `IntegrityError` up to three times. If all three
attempts fail, the request returns an error and the operator retries
manually. This is the same pattern as
`InvoiceService._next_invoice_number` (ADR-0014).

### 4.5 Overrides

A tenant may supply a member number during bulk import if their
existing paper records already use one. The service accepts an
external number if it is unique within the tenant and matches the
format. Numbers that do not match the format are rejected. The
tenant admin is warned in the import preview.

See **ADR-0020** for the full decision record.

---

## 5. Member data fields

The member record is the SACCO's authoritative record of a person.
Every field below is stored in the `members` table, encrypted or not,
as marked.

### 5.1 Identity

| Field | Required | Encrypted | Notes |
|---|---|---|---|
| `member_no` | yes | no | Generated. See section 4. |
| `first_name` | yes | no | |
| `middle_name` | no | no | |
| `last_name` | yes | no | |
| `date_of_birth` | yes | no | Date only. Age gates lending, not saving. |
| `gender` | yes | no | `male` / `female` / `other` / `undisclosed`. |
| `nin` | no | yes | NIN. Encrypted as `nin_enc`, indexed as `nin_hash`. |
| `email` | no | no | Plain text. Not used for authentication. |

### 5.2 Contact

| Field | Required | Encrypted | Notes |
|---|---|---|---|
| `phone` | yes | yes | Canonical `+2567XXXXXXXX` (mobile) or `+256[34]XXXXXXXX` (landline). Uganda only at Phase 2. |
| `address` | no | no | Free text. |

### 5.3 Membership

| Field | Required | Encrypted | Notes |
|---|---|---|---|
| `branch_id` | yes | no | The branch where the member joined. |
| `joined_at` | yes | no | Defaults to the registration timestamp. |
| `status` | yes | no | See section 3. |
| `photo_doc_id` | no | no | FK to a `member_documents` row. |
| `signature_doc_id` | no | no | FK to a `member_documents` row. |

### 5.4 Masking

NIN and phone are encrypted at rest (see ADR-0006). In the UI:

- Members without the `members.pii.read` permission see a masked form
  in list and detail views: NIN as `CMXXXXXXX890AB` (first two and
  last three characters visible), phone as `+2567XXXXX890` (first
  six and last three visible).
- Members with `members.pii.read` see the full value.
- Exports (CSV, PDF statement, membership card) mask by default.
  A user with `members.pii.read` may request an unmasked export;
  the request is audited.

The masked form is computed server-side. The raw values never reach
a template that has not been authorised to display them.

### 5.5 Validation

| Field | Rule |
|---|---|
| `first_name`, `last_name` | 1–60 characters; letters, spaces, hyphens, apostrophes. |
| `middle_name` | 0–60 characters; same rule. |
| `date_of_birth` | A valid date; not in the future; age ≤ 120 years. |
| `gender` | One of the allowed values. |
| `nin` | See section 6.2. |
| `phone` | Canonical `+2567XXXXXXXX` or `+2563XXXXXXXX`. Uganda only at Phase 2. |
| `email` | Valid email shape if supplied. Not verified. |

---

## 6. KYC process

KYC is the process of establishing that a member is who they claim
to be. It is a regulatory requirement (DPA 2019, UMRA Tier-4 rules)
and a practical one: a SACCO that lends to unverified members cannot
recover from them.

### 6.1 KYC states

KYC does not have its own table. It is captured by the member's
`status` (section 3) plus the presence of certain fields and
documents.

| KYC level | What is present | Member status |
|---|---|---|
| None | Draft record; missing required fields | `draft` |
| Partial | Required fields present; no NIN or photo | `pending_kyc` |
| Complete | Required fields, NIN, photo, and one next of kin | `active` |

A tenant configures whether the NIN and photo are mandatory in
`TenantConfig.settings.kyc_requirements`. The default is:

    {
      "nin_required": true,
      "photo_required": true,
      "next_of_kin_required": true,
      "beneficiary_required": false
    }

A tenant may relax these; the member's `status` follows whichever
combination the tenant has chosen.

### 6.2 NIN validation

A Uganda NIN has the form:

- Two-letter prefix: `CM` (male) or `CF` (female).
- Ten alphanumeric characters.
- Two-character suffix, currently unused by the format but reserved.

Total length: 14 characters.

Validation is layered:

1. **Format.** A regex check for `^(CM|CF)[A-Z0-9]{10}[A-Z0-9]{2}$`.
   Fails fast; no network call.
2. **Checksum.** Not currently defined by NIRA. Skipped.
3. **Existence.** A call to NIRA confirms the NIN belongs to a
   living person with the given name.

In Phase 2, only step 1 runs. Steps 2 and 3 are Phase 8, when the
real NIRA integration lands. The architecture reserves a slot for
them so that Phase 8 does not require a schema change:

- `members.nin_enc`, `members.nin_hash` — always present when a NIN
  is supplied.
- `members.nira_verified_at` — nullable timestamp; set when NIRA
  confirms. Not populated in Phase 2.
- `members.nira_verified_name` — nullable text; the name NIRA
  returned. Not populated in Phase 2.

The `KycService` exposes a method `verify_nin(nin)` that returns
`(ok, reason)`. In Phase 2 it only runs the regex. In Phase 8 it
adds the NIRA call. The interface does not change.

### 6.3 Duplicate detection

Before a NIN is written, the service computes
`blind_index(nin, tenant_id)` and checks for an existing member with
the same `nin_hash` in the same tenant. A match is a hard error: two
members cannot share a NIN within a tenant.

Across tenants, no check is possible — and none is wanted. Two
SACCOs may have the same person as a member; the SACCOs do not know
about each other, and the platform does not reveal it.

### 6.4 Document requirements

If `kyc_requirements.photo_required` is true, the member must have
at least one `photo` document before `pending_kyc → active` will
succeed. The service checks this and returns a specific error if the
photo is missing.

The NIN card itself is captured as a document of kind `nin_card`. It
is not required, but its presence is recorded.

### 6.5 Re-verification

KYC is not permanent. A tenant admin can move an `active` member back
to `pending_kyc` for re-verification. The reason is recorded in the
audit log. The member cannot transact until a manager re-activates
them.

A Phase 9 feature (scheduled KYC refresh) is not part of Phase 2.

---

## 7. Next of kin and beneficiaries

Two related but distinct concepts.

### 7.1 Next of kin

The person the SACCO contacts in an emergency or in the event of
the member's death. A member may have one or more; one is marked
`is_primary`.

Fields: full name, relationship, phone, address.

A next of kin does not receive any money. They are a contact.

### 7.2 Beneficiaries

The people who receive the member's savings, shares, and any
insurance payout on death. A member may have one or more.

Fields: full name, relationship, phone, share percentage.

**Sum of shares.** The `share_percent` fields across all
beneficiaries of one member must sum to 100. If only one beneficiary
exists, their share is 100. The service enforces this at write time;
the UI shows the running total.

**No beneficiaries.** A member with no beneficiaries is permitted.
On death, the SACCO follows its own by-laws (typically the primary
next of kin, then the estate). The system does not enforce this;
it only records what the member declared.

### 7.3 Validation

- Name and relationship are required on both.
- Phone is optional, encrypted if present.
- Share percentage is a positive decimal, at most two decimal
  places, between 0.01 and 100.00.
- The sum of shares must equal exactly 100.00.

---

## 8. Document management

Documents are stored in object storage (S3 in production, a local
filesystem shim in dev). The database records metadata only: the
storage key, MIME type, size, checksum, uploader, and kind.

### 8.1 Document kinds

| Kind | Purpose | Typical MIME types |
|---|---|---|
| `nin_card` | Scanned or photographed NIN card | `image/jpeg`, `image/png`, `application/pdf` |
| `photo` | Passport-style photograph of the member | `image/jpeg`, `image/png` |
| `signature` | Specimen signature | `image/jpeg`, `image/png` |
| `other` | Any other supporting document | `image/jpeg`, `image/png`, `application/pdf` |

### 8.2 Upload flow

Documents do not pass through the application. The flow is:

1. The browser asks the app for a presigned PUT URL.
2. The app returns a URL valid for 15 minutes.
3. The browser uploads the file directly to storage.
4. The browser tells the app the upload is complete.
5. The app verifies the checksum and records the
   `member_documents` row.

The file bytes never traverse the Flask process. This keeps the app
light and avoids a proxy through which a large file would have to
pass.

### 8.3 Storage layout

    <bucket>/
      tenant/
        <tenant_id>/
          member/
            <member_id>/
              <kind>/
                <uuid>.<ext>

Rationale:

- **One bucket, prefix per tenant.** Simpler to operate than a
  bucket-per-tenant model, which multiplies IAM policies, lifecycle
  rules, and cross-region replication configuration.
- **Tenant in the path** is defense-in-depth. RLS is the real
  isolation; the path is a second line.
- **UUID filename** avoids collisions and does not leak the member's
  name or NIN into the storage key.
- **Kind as a folder** makes lifecycle policies easy ("delete all
  `other` documents older than 90 days").

The bucket is private. Downloads are served via short-lived
presigned GET URLs.

### 8.4 Deletion

Deleting a member document is a soft delete of the
`member_documents` row plus an object-storage deletion. The audit log
records the deletion. A document referenced by `photo_doc_id` or
`signature_doc_id` on the member cannot be deleted until the
reference is cleared.

### 8.5 Size limits

| Kind | Max size |
|---|---|
| `nin_card` | 5 MB |
| `photo` | 2 MB |
| `signature` | 1 MB |
| `other` | 10 MB |

Files above the limit are rejected at presign time.

---

## 9. Search and lookup

### 9.1 What can be searched

| Field | Method | Notes |
|---|---|---|
| Member number | Exact, prefix | `MBR-2026-000042`, `MBR-2026-` |
| Name | Trigram, fuzzy | `pg_trgm` over the full name |
| NIN | Exact only | Blind index lookup; no fuzzy |
| Phone | Exact only | Blind index lookup; no fuzzy |

Fuzzy search on names is the default. Exact search on NIN and phone
is deliberate: a partial NIN match would leak information.

### 9.2 Name matching

The name search index is a `pg_trgm` GIN index over the expression
`first_name || ' ' || coalesce(middle_name, '') || ' ' || last_name`,
lowercased and trimmed. A query `naka` matches a member named
`Nakato`, `Nakabugo`, or `Nakawuki`.

Trigram matching is tolerant of:

- Transposed letters (`Nakto` → `Nakato`).
- Missing letters (`Nkato` → `Nakato`).
- Common misspellings.

It is not tolerant of:

- Different names entirely.
- Names in different scripts (Phase 2 is Latin-script only).

### 9.3 NIN and phone lookup

Both use the blind index. The input is normalised (NIN uppercase,
phone canonical form) and hashed with the per-tenant key. The hash
is compared against `nin_hash` or `phone_hash`.

Because the hash is deterministic within a tenant, exact lookups
are fast (B-tree index) and correct. A partial match is impossible
by design: two different NINs produce two unrelated hashes.

### 9.4 Result ranking

Name search returns results ordered by:

1. Exact full-name match (highest).
2. Similarity score from `pg_trgm`.
3. Member number (tiebreak, ascending).

Results are paginated at 25 per page. A search that returns more
than 25 results shows a "refine your search" prompt.

### 9.5 Scope

All searches run within the current tenant. RLS enforces this at the
database level; the application does not need to add `WHERE
tenant_id = ...` (though it does, as a defence).

A platform admin can search across tenants from the admin console
(Phase 1 Part 4), subject to the same audit rules as any other
cross-tenant read.

---

## 10. Bulk import

SACCOs bring existing paper or spreadsheet records. Bulk import is
how those records enter the system. It is the single most common way
a new tenant loads its data.

### 10.1 File format

An `.xlsx` file (Excel 2007 or later). One sheet. Row 1 is the
header.

### 10.2 Required columns

The following columns must be present and non-empty for every row:

| Column | Meaning |
|---|---|
| `first_name` | |
| `last_name` | |
| `date_of_birth` | ISO date or a date-formatted cell |
| `phone` | Any reasonable format; normalised on import |

If any required column is missing from the header, the import is
rejected before any rows are read.

### 10.3 Optional columns

| Column | Meaning |
|---|---|
| `middle_name` | |
| `email` | |
| `nin` | Validated if present |
| `gender` | `male` / `female` / `other` / `undisclosed` |
| `address` | |
| `branch_code` | Must match an existing branch's code |
| `joined_at` | ISO date; defaults to import time |
| `member_no` | If the SACCO uses its own scheme; validated against section 4.1 |
| `next_of_kin_name` | |
| `next_of_kin_relationship` | |
| `next_of_kin_phone` | |
| `beneficiary_name` | |
| `beneficiary_relationship` | |
| `beneficiary_phone` | |
| `beneficiary_share_percent` | |

One row creates at most one next of kin and at most one beneficiary.
A member with more than one of either is imported via the UI after
the initial load.

### 10.4 Dry-run preview

The import flow is two-step:

1. **Preview.** The file is parsed, validated row by row, and a
   summary is shown:
   - Total rows.
   - Rows that will be imported.
   - Rows with errors, with the row number and the error.
   - Rows that will be skipped (duplicate NIN, duplicate member
     number).
   - The first 50 valid rows in full, so the operator can sanity-
     check the mapping.

   No database writes occur during preview.

2. **Commit.** The operator confirms. The service inserts in
   batches of 500. Progress is reported back to the browser.

### 10.5 Error handling

- A row with a missing required field is rejected; the row number
  and the missing field are reported.
- A row with an invalid field (bad date, bad NIN format) is
  rejected; the row number and the reason are reported.
- A row with a duplicate NIN or member number within the file is
  rejected.
- A row with a duplicate NIN or member number against the existing
  database is rejected.
- Valid rows are imported regardless of invalid rows. The operator
  sees exactly which rows failed and why, and can fix the source
  file and re-import only the failed rows.

This is "partial success by design". Rejecting the whole file
because three rows have typos would be hostile.

### 10.6 Performance

The exit criterion is **1,000 members in under 30 seconds**. The
implementation must:

- Use bulk inserts, not one insert per row.
- Cache the per-tenant `blind_index` key once per import, not once
  per row.
- Cache the branch lookup table.
- Commit in batches of 500.

The `pg_trgm` index is deferred until after the import (build it at
the end, not per row). This is a standard technique for bulk loads.

### 10.7 Import status

An import does not create a persistent record. The summary is shown
to the operator and then discarded. If the operator needs a record,
they can download the error report as a CSV. A `member_imports`
table is a Phase 11 concern if the need arises.

### 10.8 Rate limits

Bulk import is rate-limited to 5 imports per hour per tenant. This
protects the database from an accidental loop.

---

## 11. Statements and cards

Two printable documents are generated per member.

### 11.1 Member statement

A PDF summarising the member's position. In Phase 2, the statement
covers only the member's profile and KYC status. In Phase 3 it gains
savings, in Phase 4 loans, in Phase 5 GL-based balances.

Sections:

1. Header — SACCO name, member number, member name, statement date.
2. Member details — name, contact (masked unless the requester has
   `members.pii.read`), joined date, branch, status.
3. KYC summary — verified, pending, or incomplete.
4. Account summary — a placeholder in Phase 2; populated from
   Phase 3 onwards.

### 11.2 Membership card

A small printable card (credit-card sized) showing:

- SACCO name and logo.
- Member name.
- Member number.
- Photo (if present).
- Issue date.
- A QR code encoding the member number (for future check-in
  workflows).

The card does not include the NIN or phone. It is designed to be
carried; no sensitive data travels with it.

### 11.3 Print CSS

Both documents render in the browser first (HTML) and are printed
via the browser's print dialog. A server-side PDF generator
(`WeasyPrint` or `wkhtmltopdf` — decided at implementation time)
provides a downloadable PDF for the same content. The HTML and PDF
share the same template and the same data.

### 11.4 Audit

Statement and card generation is audited. The audit row records
whether the PII was unmasked in the output.

---

## 12. Permissions

The following permissions govern the Members module.

| Permission | Grants | Roles |
|---|---|---|
| `members.read` | View list and detail | `tenant_admin`, `manager`, `teller`, `loan_officer`, `accountant`, `auditor` |
| `members.write` | Create and edit | `tenant_admin`, `manager`, `loan_officer` |
| `members.delete` | Soft delete a draft or pending member | `tenant_admin`, `manager` |
| `members.import` | Bulk import | `tenant_admin`, `manager` |
| `members.pii.read` | See unmasked NIN and phone | `tenant_admin`, `manager` |

The `members.pii.read` permission is new in Phase 2. It is
deliberately narrower than `members.read`: an auditor can see the
member list without seeing raw NINs. The default for
`members.read` includes roles that should see the member but not
their sensitive identity fields.

Adding a permission means updating both
`app/core/security/rbac.py` and the catalogue in
`docs/22_expanded_repository_tree.md`.

---

## 13. Savings and shares

Delivered in Phase 3. See:

- `docs/26_phase3_plan.md` — the working plan
- `docs/24_phase3_closure.md` — auditor-facing closure summary
- `docs/phase3_state.md` — the resume point; four exit criteria
  verified

The savings module covers product catalogue, account opening,
deposits, withdrawals (maker-checker above threshold), interest
accrual, and passbook printing. The shares module covers product
catalogue, purchases, transfers, redemptions, minimum holding
enforcement, dividend declarations with largest-remainder
allocation, and share certificates.

Both modules post to the general ledger in the same transaction
as the member-visible change (ADR-0028).

---

## 14. Teller cash

Delivered in Phase 3. Cash sessions track a teller's drawer for a
day: opening count, movements in and out, closing count, and
variance handling. See `docs/adr/0027-cash-session-variance.md`.

---

## 15. Loans

Phase 4 adds lending. Where Phase 3 established *what members
hold* (savings, shares), Phase 4 establishes *what members owe*:
loan contracts, repayment schedules, interest on outstanding
balances, arrears, penalties, and loan loss provisioning.

A SACCO that saves, shares, and lends — the standard trio — can
run on the platform at Phase 4 close.

Parts 1 and 2 are on disk and behave as described below. Parts
3–10 sketch the remaining scope; each subsection names the phase
and ADR that will fill it in.

### 15.1 Loan products (Part 1 — complete)

A loan product is a template for a class of loans. Every loan
belongs to exactly one product; the product's parameters are
snapshotted onto the loan at disbursement, so a later edit to the
product does not retroactively change a live loan.

| Field | Purpose |
|---|---|
| `code`, `name` | Identity and label |
| `interest_method` | `flat` or `declining_balance` (ADR-0031) |
| `interest_rate` | Monthly rate, e.g. `2.000000` = 2%/month |
| `min_amount` / `max_amount` | Amount bounds |
| `min_term_months` / `max_term_months` | Term bounds |
| `max_savings_multiple` | Cap on loan vs member savings |
| `requires_guarantors` | 0, 2, or 3 (SACCO by-law pattern) |
| `penalty_rate_per_day` | Optional; flat daily penalty for late payment |
| `schedule_frequency` | `daily`, `weekly`, `monthly`, or `bullet` |
| `active` | Products can be deactivated without deletion |

Loan products carry first-class fee definitions
(`loan_product_fees`), not just an interest rate. A product may
charge a processing fee (percentage of principal, deducted at
disbursement), an insurance fee, an SMS notification fee, a
late-payment fee, or an early-settlement fee. Each has its own
basis (percentage, fixed, or per-instalment) and timing (upfront,
at disbursement, or accrued).

Four starter products seed for every new tenant: `EMERG`
(Emergency Loan), `BUSINESS` (Business Loan), `DEVELOP`
(Development Loan), and `AGRI` (Agricultural Loan, bullet
repayment). A SACCO may add, edit, or deactivate products.

**Interest method.** Declining balance with a monthly rest is the
modern SACCO norm; flat interest is still common in smaller
SACCOs and in member-facing marketing ("3% per month on the
original balance"). Both are supported (ADR-0031).

**Approval tier.** Per ADR-0032 §D1, every product has an
`approval_threshold` (default 500,000 UGX). Loans at or below the
threshold follow a single-approver workflow; loans above it
require a user with `loans.approve.large`. The threshold is a
product parameter, so a SACCO can be strict on one product and
loose on another.

**Lender edition note.** `loan_products` and the amortisation
engine are edition-agnostic. A lender tenant and a SACCO tenant
share the same product table; they differ only in configuration.
Two decisions keep the lender option open: first-class fees
rather than an interest-only product, and a schedule frequency
that supports daily, weekly, monthly, and bullet — not just
monthly. See `docs/27_lender_edition_note.md`.

### 15.2 Loan applications (Part 2 — complete)

A loan application is a member's request to borrow. It moves
through seven states (ADR-0036 §D1):

| State | Meaning |
|---|---|
| `draft` | Being prepared; not visible to approvers |
| `submitted` | Waiting for review |
| `under_review` | A reviewer is working on it |
| `approved` | Approved; not yet disbursed |
| `rejected` | Refused; may be revised |
| `withdrawn` | Withdrawn by the applicant |
| `disbursed` | The application's loan has been disbursed |

Transitions, and the permission required:

| From | To | Who | Requires reason? |
|---|---|---|---|
| `draft` | `submitted` | Applicant (`loans.apply`) | No |
| `submitted` | `under_review` | Reviewer (`loans.review`) | No |
| `submitted` | `approved` | Approver (`loans.approve`) | No |
| `submitted` | `rejected` | Approver (`loans.reject`) | Yes |
| `submitted` | `withdrawn` | Applicant | No |
| `under_review` | `approved` | Approver (`loans.approve`) | No |
| `under_review` | `rejected` | Approver (`loans.reject`) | Yes |
| `under_review` | `withdrawn` | Applicant | No |
| `rejected` | `draft` | Applicant | No (a free-form note is encouraged) |
| `approved` | `disbursed` | Disbursement route (Part 4) | No |
| `withdrawn` | `draft` | Applicant (within 30 days) | No |

Rules:

- **Approval is a positive act.** Silence is not approval. A
  submitted application stays submitted until someone acts on it.
- **A rejected application is editable.** The member can revise
  and resubmit — the same application, not a new one. This
  preserves the paper trail and avoids a stack of near-identical
  applications (ADR-0032 §D6).
- **A withdrawn application is reversible for 30 days**
  (ADR-0032 §D10). After that, it is archived.
- **The application's product terms are snapshotted at submit
  time.** A later edit to the product does not change an in-flight
  application. The snapshot includes the product's current
  `approval_threshold`, so the tier is judged against the rules in
  force at submit (ADR-0032 §D9).
- **An application that has been disbursed cannot be reused.** A
  member who wants a second loan files a new application.

Application creation validates:

- Member status is `active` and not deleted.
- Product is active.
- Requested amount is within `min_amount` / `max_amount`.
- Requested term is within `min_term_months` / `max_term_months`.
- Amount does not exceed `max_savings_multiple × savings balance`
  (the SACCO by-law cap).

Submission additionally validates:

- Guarantor requirements are met (see 15.3).
- The member's savings balance is still sufficient for the cap
  (savings may have been withdrawn between draft and submit).

**Status.** Parts 1 and 2 deliver the product catalogue and the
application lifecycle up through submission and withdrawal. The
`under_review`, `approved`, and `rejected` transitions land in
Part 3.

### 15.3 Guarantors (Part 2 — complete)

Most SACCOs require 2–3 guarantors for any loan above a small
amount. A guarantor pledges part of their savings as collateral
against the borrower's loan.

A `loan_guarantor` row records:

- Which member is guaranteeing.
- How much they pledge.
- Whether they have consented (`proposed`, `accepted`, `declined`).

Rules:

- A guarantor must be a member of the same SACCO.
- A member cannot guarantee their own loan.
- A member can appear as a guarantor on multiple loans, but only
  once per application.
- The pledged amount cannot exceed the guarantor's current active
  savings balance at the time of the pledge.
- Guarantors can be added or removed while the application is in
  `draft`. Once the application is submitted, guarantors cannot be
  added or removed — the guarantee is part of the submitted file.
- A `proposed` guarantee can be accepted or declined. Only accepted
  guarantees count toward the product's `requires_guarantors`
  threshold.
- Once accepted, a guarantor cannot be removed from a `draft`
  application. To change guarantors after submit, the applicant
  withdraws the application, edits, and resubmits.

The guarantor's savings are not frozen at the time of the pledge
(they remain available for withdrawal until disbursement). The
disbursement route in Part 4 re-checks each guarantor's balance
and refuses disbursement if any guarantor's savings have dropped
below their pledge.

### 15.4 Approval workflow (Part 3 — complete)

Once submitted, an application moves through review and approval. A
reviewer at the manager role sets it to `under_review`; the tier is
decided by comparing `requested_amount` to `threshold_at_submission`
(frozen from the product at submit time). Applications at or below the
threshold require one manager approval; those above require both a
manager approval and a second-tier `loans.approve.large` approval
(typically `tenant_admin`). Self-approval is refused — the approver
cannot be the member who submitted. A rejection requires one of seven
codes (ADR-0032 §D5) plus a free-form reason; both are stored on the
application.

See ADR-0032. The tier is decided by comparing the application's
`requested_amount` to its `threshold_at_submission`:

- **At or below the threshold** — single-approver workflow. A user
  with `loans.approve` approves or rejects.
- **Above the threshold** — committee workflow. A user with
  `loans.approve.large` approves or rejects on behalf of the
  committee.

Self-approval is refused: the user who submitted an application
cannot be the one to approve it. The narrow exception in ADR-0032
§D4 (single-person SACCOs, small loans only) is off by default and
requires an explicit `TenantConfig.settings.allow_self_approval_small`
toggle.

Rejection requires a reason code from a fixed set:

    insufficient_savings, insufficient_guarantors,
    poor_repayment_history, exceeds_product_limit,
    member_not_eligible, business_not_viable, other

The code is stored on the application (`rejection_code`) for
reporting; a free-form note (`rejection_reason`) captures the loan
officer's explanation. Both are required for a rejection
(ADR-0032 §D5).

Approving a loan does not disburse it (ADR-0032 §D8). Disbursement
is a separate action, gated by `loans.disburse`.

### 15.5 Disbursement (Part 4 — complete)

An approved application becomes a `loans` row in `pending_disbursement`
state when `loan_service.create_from_application` is called. Disbursement
sets `disbursed_at`, computes `maturity_date` from `term_months` and
`schedule_frequency`, flips status to `active`, generates the
`loan_schedule`, and posts a balanced GL entry (DR `1100 Loans
Receivable`, CR `1010 Cash`). One approved application yields exactly
one loan (unique `(tenant_id, application_id)`).

*Populated by Phase 4 Part 4.*

### 15.6 Repayment schedule (Part 4 — complete)

`schedule_service.build_schedule` generates one row per installment
with `principal_due`, `interest_due`, and `penalty_due`. Two interest
methods are supported (`flat`, `declining_balance`) and four
frequencies (`daily`, `weekly`, `monthly`, `bullet`). Rounding uses
the largest-remainder method so the final balance is exactly zero — no
unallocated cent ever lands in a suspense account.

*Populated by Phase 4 Part 4.*

### 15.7 Repayment posting (Part 5 — complete)

`repayment_service.post` allocates each payment across four buckets in
FIFO order: penalty first, then interest, then principal, then credit
(an overpayment held as a member liability). The allocation is frozen
on the `loan_transactions` row so a later rate change cannot
retroactively alter a paid installment. Row locks (`SELECT … FOR
UPDATE`) prevent concurrent postings on the same loan. The GL entry is
posted inline; a loan whose three primary balances reach zero
auto-closes (ADR-0036 §D4).

*Populated by Phase 4 Part 5.*

### 15.8 Interest accrual (Part 6 — complete)

`accrual_service.accrue_one` computes daily interest on the outstanding
principal for the elapsed window (exclusive-start anchor, calendar-month
day count reconciling with `schedule_service`) and buffers it in
`interest_accrued_unposted`. Month-end posting rounds the buffer
half-up and posts to GL (DR `1110 Interest Receivable`, CR `4000
Interest Income`). The CLI command `flask loans accrue --as-of
--dry-run` runs the same path without writing.

*Populated by Phase 4 Part 6.*

### 15.9 Arrears and penalties (Part 7 — complete)

`aging.compute_dpd` computes days-past-due per loan from the oldest
unpaid scheduled installment. `penalty_service` accrues a daily penalty
on the non-compounding base (principal + interest, not penalty itself),
starts after a per-product `grace_days`, and caps lifetime penalty at
`penalty_cap_percent` of principal (ADR-0034). Status flips between
`active` and `in_arrears` as DPD crosses zero; month-end posting follows
the same half-up rounding as interest. CLI: `flask loans penalise
--as-of --dry-run`.

*Populated by Phase 4 Part 7.*

### 15.10 Loan loss provisioning (Part 8 — complete)

`provision_service.run_provision` assigns every active loan to one of
five aging buckets (`'1'`–`'5'`) based on DPD, computes the required
provision per bucket, and writes one `loan_provisions` row per loan only
when the delta from the prior run is non-zero. Rates default to
UMRA-typical values and can be overridden per tenant via
`TenantConfig.settings.loan_provision_rates`. The GL entry is a single
delta entry (DR `5030 Provision Expense` / CR `1090 Allowance for Loan
Losses`) covering all loans in that run; per-loan rows are the
computation audit trail. CLI: `flask loans provision --as-of
--dry-run`. Idempotence within a run date is enforced by a unique
constraint.

*Populated by Phase 4 Part 8.*

### 15.11 Restructuring (Part 8a — pending)

*Populated by Phase 4 Part 8a.*

### 15.12 Statement and passbook (Part 9 — pending)

*Populated by Phase 4 Part 9.*

---

## 16. Accounting and reports

The accounting surface is what makes every other module auditable: every
money movement across savings, shares, cash, loans, and bank
reconciliation writes a balanced journal entry. This section covers the
chart of accounts, the journal, the three financial statements, bank
reconciliation, and manual journal adjustments.

### 16.1 Chart of accounts

Every tenant has a chart of accounts (`gl_accounts`), seeded at
provisioning with 26 accounts spanning the five standard types
(`asset`, `liability`, `equity`, `income`, `expense`). The chart covers
member savings and shares, cash in hand and in transit, loan principal
and interest receivable, allowance for loan losses, member loan credits,
and the income accounts for interest, penalties, fees, and recoveries.

Accounts are tenant-scoped: a SACCO can add, rename, or deactivate an
account without affecting another tenant's chart. The `type` field is
what the financial statements key on — a chart account whose type is
unknown or unclassified surfaces as a `ReportError` at render time
rather than silently dropping from the report.

### 16.2 Journal and trial balance

Every posting is a `journal_entries` row with 2+ `journal_lines`
splitting it across accounts. The entry is immutable once posted; a
correction is a reversal plus a new entry, never an edit. This is what
makes the trial balance a fact rather than a snapshot — running it as
of any date returns the sum of every posting up to that date, and it
balances by construction (CHECK constraint enforces
`total_debit = total_credit` on every entry).

`source_kind` records what produced the posting (`savings.deposit`,
`loans.interest`, `cash.session.close.variance.short`, `journal.adjustment`,
etc.). The set is validated at `GLService.post()` time against a
`KNOWN_SOURCE_KINDS` frozenset — a typo raises at the boundary rather
than creating an orphan entry no service owns.

Users with `accounting.read` view the trial balance at
`/accounting/trial-balance`, filtered by as-of date.

### 16.3 Financial statements

Three read-only reports, gated on `report.view` (export on
`report.export`), each with HTML and CSV output:

- **Income statement** — income and expenses for a chosen period, with
  prior-period comparative. Period is picked from a form with
  month, quarter, year, or custom start/end.
- **Balance sheet** — assets, liabilities, equity as of a date, with
  prior-fiscal-year-end comparative. A member-facing PDF is out of
  scope; HTML and CSV only.
- **Cash flow** — movements in cash accounts (bank, cash in hand, cash
  in transit, mobile money wallets), classified into operating,
  investing, and financing categories.

The classification logic lives in `app/tenants/reports/classification.py`:
`CASH_ACCOUNTS`, `CASH_FLOW_CATEGORY`, `INCOME_STATEMENT_SECTIONS`,
`BALANCE_SHEET_SECTIONS`. A new source kind or chart account that is not
classified raises `ReportError` at render time — reports cannot silently
misrepresent.

### 16.4 Bank accounts and reconciliation

A SACCO records its bank accounts at `/bank/`. Each `bank_accounts` row
carries the bank name, account number, currency, an opening balance, and
a link to its GL account (`gl_account_id`). Mobile money wallets
(`account_type = 'momo'`) are treated as virtual bank accounts so the
consolidated cash position is a single view across cash box, MoMo, and
banks.

Reconciliation is a three-step workflow:

1. **Import** — upload a CSV of the bank statement. The importer
   resolves header aliases (`date` / `value date`, `description` /
   `narration`, `debit` / `withdrawal`, `credit` / `deposit`, etc.),
   handles UTF-8 and CP1252 encodings, ISO and d/m/Y and m/d/Y dates,
   currency symbols and thousands separators, and checks balance
   continuity row-by-row. Duplicate uploads (same sha256 bytes for the
   same account) are refused.
2. **Match** — each statement line is matched to a journal entry either
   automatically (date ±1 day, amount, direction; closest-date candidate
   preferred; already-matched entries excluded) or manually. A match
   can be undone; the reconciliation state at any point is fully
   re-buildable from the statement lines.
3. **Finalise** — freeze the GL closing balance into a
   `bank_reconciliations` row with the matched/unmatched counts and the
   difference. A later journal reversal does not retroactively alter the
   finalised reconciliation — that is the audit-trail guarantee.

Unmatched statement lines offer a **"Record adjustment"** button that
opens the journal-adjustment form pre-staged with the bank-side leg
(§16.5). The counter-line is left blank: guessing the correction is what
the review queue exists to avoid.

Reconciliation is gated on `bank.reconcile`; the interim assignment
(ADR-0042 §D11) grants it to `tenant_admin`, `manager`, and `accountant`.

### 16.5 Manual journal adjustments

Not every accounting correction has a source transaction. A bank fee
booked to the wrong period, an opening-balance correction, a
reclassification between two expense accounts — these are entered as
manual journal adjustments, staged, and reviewed before they touch the
ledger.

**Lifecycle.** An adjustment moves through five states:

- `draft` — created, lines staged, not submitted
- `pending_approval` — submitted; approver sees it in the review queue
- `posted` — approved; a balanced `journal_entries` row was created and
  its id is stored on the adjustment
- `rejected` — approver declined; rejection reason recorded
- `voided` — was posted, then reversed; the linked journal entry is
  reversed at its **original posting date** so the void nets to zero in
  the same accounting period

**Maker-checker.** The preparer and the approver must be different
users, even when a single role holds both `journal.adjustment.prepare`
and `journal.adjustment.approve` (the `manager` role does). Self-approval
is refused per-row, not per-role. A `pending_approval` adjustment cannot
be voided — it is rejected instead.

**Lines.** Each adjustment carries a `lines` JSONB array of DR/CR rows
with decimal *strings* (not floats) to avoid JSONB round-trip drift. On
approval, `GLService.post()` writes them into `journal_lines` (the
authoritative ledger); the `lines` column on the adjustment remains as
the historical record of what was staged and approved.

**Permissions.**

| Permission | Held by |
|---|---|
| `journal.adjustment.read` | `tenant_admin`, `manager`, `accountant`, `auditor` |
| `journal.adjustment.prepare` | `tenant_admin`, `manager`, `accountant` |
| `journal.adjustment.approve` | `tenant_admin`, `manager` |

The separation is the point: an accountant can prepare a correction but
cannot approve their own (or anyone's) adjustment. An auditor can read
the review queue but neither prepare nor approve.

---

## 17. Group workflows

The Group Edition is a separate spec. See
`docs/05_functional_spec_group.md`. A SACCO Edition tenant does not
see group workflows, and vice versa. The `edition` column on the
`tenants` table controls which modules are visible.

---

## 18. Payments and notifications

Placeholder. Populated by Phase 7.

---

## 19. Member portal and USSD

Placeholder. Populated by Phase 8.

---

## 20. Open questions

The following are open questions about the SACCO Edition that this
spec does not settle. They are recorded here so they are not
forgotten.

1. **NIN checksum.** NIRA has not published a checksum algorithm.
   If it does, `KycService.verify_nin` gains a step 2. Phase 8 at
   the earliest.
2. **Other African IDs.** A member who is a foreign national may
   present a passport or another country's ID. Phase 2 accepts only
   Ugandan NINs. A future `member_id_documents` table could hold
   multiple identity documents; not in scope.
3. **Multiple phone numbers.** A member may have a primary and a
   secondary phone. Phase 2 stores one. Adding a secondary is a
   Phase 3 concern when savings notifications need it.
4. **KYC for minors.** A member under 18 is permitted by some
   SACCOs, with a guardian. Phase 2 permits the member record but
   does not model the guardian link. See `docs/01_vision_scope.md`
   for the age policy.
5. **Self-service KYC.** A member uploading their own KYC via the
   member portal is Phase 8.
6. **Bulk KYC update.** Replacing a NIN or phone in bulk (e.g.,
   after a migration) is not supported. Each change goes through
   the member form. If the need arises, a dedicated tool is Phase 9.

---

## 21. References

- `docs/01_vision_scope.md` — why the SACCO Edition exists
- `docs/02_personas_journeys.md` — who uses it and how
- `docs/03_domain_glossary.md` — vocabulary
- `docs/05_functional_spec_group.md` — the Group Edition
- `docs/06_data_model.md` — schema reference
- `docs/07_multi_tenancy.md` — RLS mechanics
- `docs/08_security.md` — security design
- `docs/18_blueprint_conventions.md` — module layout
- `docs/21_development_phases.md` — phase roadmap
- `docs/23_handoff.md` — current state
- `docs/phase3_state.md` — Phase 3 close state
- `docs/25_phase2_plan.md` — the Phase 2 working plan
- `docs/26_phase3_plan.md` — the Phase 3 working plan
- `docs/28_phase4_plan.md` — the Phase 4 working plan
- `docs/29_phase4_scope_amendments.md` — Phase 4 and Phase 5 scope amendments
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0014 — invoice numbering (the pattern member numbering
  follows)
- ADR-0020 — member numbering
- ADR-0021 — NIN validation
- ADR-0022 — document storage layout
- ADR-0023 — member status workflow
- ADR-0031 — loan interest method
- ADR-0032 — loan approval workflow
- ADR-0033 — repayment allocation order
- ADR-0034 — arrears and penalties
- ADR-0035 — loan loss provisioning
- ADR-0036 — loan status workflow
- ADR-0037 — loan GL posting map
- Uganda Data Protection and Privacy Act, 2019
- UMRA Tier-4 SACCO regulations