# ADR-0021: NIN Validation and the NIRA Integration Slot

- **Status:** Accepted, to be implemented in Phase 2
- **Date:** Phase 2 planning
- **Deciders:** Architect, Tech Lead, Security Lead, Product Owner
- **Related:**
  - ADR-0006 (pgcrypto plus blind index for field-level encryption) —
    the NIN is the first live user of that layer
  - ADR-0020 (member numbering) — the NIN is not the member's primary
    identifier; `member_no` is
  - `docs/04_functional_spec_sacco.md` section 6.2 — the spec this
    decision formalises
  - `docs/25_phase2_plan.md` section 3 decision 2
  - `docs/08_security.md` — PII handling rules

---

## Context

A Uganda National Identification Number (NIN) is the government's
canonical identifier for a natural person. For a SACCO, verifying a
member's NIN is:

1. A **regulatory obligation.** UMRA Tier-4 rules and the DPA 2019
   require a SACCO to know its members' identities.
2. A **practical defence.** A SACCO that lends to unverified members
   cannot enforce a loan in court, cannot claim on insurance, and
   cannot recover from a member who denies having borrowed.
3. An **anti-fraud control.** Duplicate memberships, impersonation,
   and loan-stacking all depend on the SACCO not knowing who its
   members are.

Phase 2 is where the NIN enters the database. Phase 8 is where the
platform integrates with the National Identification and
Registration Authority (NIRA) to verify a NIN against the
government's register. Two questions must be settled now, before
the Phase 2 migration is written:

1. **What does "validate" mean in Phase 2?** Does the platform
   check the NIN's format only, call NIRA in real time, or defer
   existence verification entirely?
2. **How is the NIRA integration wired in Phase 8 without a schema
   change?** The NIN fields, the verification timestamp, the
   verified-name snapshot, and the retry state all have to be
   placeable on the `members` table now, even if they are not
   populated until Phase 8.

Get either wrong and Phase 8 requires a data migration on a table
that will hold the SACCO's most sensitive records.

### What is known about the NIN

- **Length:** 14 characters.
- **Prefix:** `CM` for male citizens, `CF` for female citizens.
  Other prefixes exist for foreign nationals and refugees, but NIRA
  has not published them consistently.
- **Body:** 10 alphanumeric characters.
- **Suffix:** 2 characters, currently reserved and not used.
- **Checksum:** Not published. NIRA does not document a check-digit
  algorithm the way ISBN or IBAN standards do.
- **Uniqueness:** A NIN is unique to one living person. A NIN is
  not reused after death.
- **Verification API:** NIRA publishes a verification service for
  authorized entities. Access requires a formal agreement. The
  exact API shape is not public.

### Constraints

- The platform must accept a NIN from a source it cannot fully
  trust: a member, or a staff member typing from a paper form.
- The platform must not delay saving a member record on a NIRA API
  call that may take seconds or may be down.
- The platform must not store the NIN in plaintext (ADR-0006).
- The platform must be able to answer "was this NIN verified, and
  against what name?" long after the fact, for audit and for
  disputes.
- The platform must work in dev and test without a live NIRA
  connection.

---

## Decision

### D1 — Three validation layers, only the first active in Phase 2

NIN validation is layered, from cheapest to most authoritative:

| Layer | What it checks | Phase active |
|---|---|---|
| **L1 — Format** | The NIN matches `^(CM\|CF)[A-Z0-9]{10}[A-Z0-9]{2}$` | Phase 2 |
| **L2 — Checksum** | The NIN's check digits are correct | Not defined by NIRA; reserved |
| **L3 — Existence** | NIRA confirms the NIN belongs to a living person with the given name | Phase 8 |

Phase 2 implements **only L1**. The service is structured so that
L2 (if it ever exists) and L3 are additions, not rewrites.

### D2 — L1 is a synchronous regex check

`KycService.verify_nin(nin)` runs the regex. It returns
`(ok: bool, reason: str | None)`.

- On success: `(True, None)`.
- On failure: `(False, "invalid_format")`.

The check is pure and fast. It does not touch the database, the
network, or any configuration.

The regex:

    ^(CM|CF)[A-Z0-9]{10}[A-Z0-9]{2}$

The input is normalised before matching: uppercase, whitespace
stripped. A user typing `cm 1234 5678 90ab` sees it accepted as
`CM1234567890AB`.

### D3 — L3 runs asynchronously and is optional

When Phase 8 wires the NIRA integration, the call happens **after**
the member row is written, not before.

Flow:

1. The staff member saves the member with a NIN.
2. L1 validates the format. A failure aborts the save with a
   specific error the UI can display.
3. The member row is written with `nin_enc`, `nin_hash`, and
   `nira_verified_at = NULL`.
4. A Celery task is queued: `verify_nin_with_nira(member_id)`.
5. The worker calls NIRA. On a match, it sets `nira_verified_at`
   and `nira_verified_name`. On a mismatch, it sets
   `nira_verification_status = 'failed'` and a reason.
6. The member detail page shows a "Verification pending" badge
   until the task completes, then "Verified" or "Failed — action
   required".

Rationale:

- **A NIRA outage must not block member registration.** A SACCO
  branch in Gulu does not stop serving members because NIRA's API
  is slow.
- **The staff member's job is to enter the data correctly.** They
  cannot fix a NIRA mismatch by retyping the NIN.
- **Audit benefits.** The NIN is on record with a timestamp even
  if NIRA never answers. If NIRA later answers "mismatch", the
  history is intact.

The task is idempotent: calling it twice for the same member has
the same effect. It retries with exponential backoff (Phase 7
mechanism) and moves to a dead-letter queue after five failures.

### D4 — Schema reserves the slots now

The `members` table includes the following columns in Phase 2,
even though only the first two are populated before Phase 8:

| Column | Type | Populated in Phase 2 | Populated in Phase 8 |
|---|---|---|---|
| `nin_enc` | `BYTEA` | yes | yes |
| `nin_hash` | `CHAR(64)` | yes | yes |
| `nira_verified_at` | `TIMESTAMPTZ` | no (always NULL) | yes |
| `nira_verified_name` | `VARCHAR(200)` | no (always NULL) | yes |
| `nira_verification_status` | `VARCHAR(20)` | no (always NULL) | yes |
| `nira_verification_reason` | `VARCHAR(200)` | no (always NULL) | yes |

`nira_verification_status` takes one of:

    NULL          -- not yet attempted (Phase 2 default)
    'pending'     -- queued or in flight
    'verified'    -- NIRA confirmed
    'failed'      -- NIRA rejected
    'unavailable' -- NIRA could not be reached after retries

A `CHECK` constraint on `nira_verification_status` allows only
these values plus NULL.

Rationale for reserving the slots in Phase 2:

- **No data migration in Phase 8.** Adding six nullable columns to
  a table with millions of rows is a migration that locks the
  table and rewrites the disk pages. On a busy SACCO tenant this
  is a multi-minute outage. Reserving them now avoids that.
- **No ambiguity in queries.** A query like "show members whose
  KYC is complete" needs to know whether the NIRA fields exist.
  Reserving them means the query is written correctly from day
  one.
- **Cheap.** Six nullable columns, four of which are always NULL
  in Phase 2, cost nothing measurable.

### D5 — L1 failure is a hard block on save

If the NIN is present and fails L1, the save is refused. The UI
shows: "This NIN does not look like a valid Uganda NIN. A NIN is
14 characters, starting with CM or CF."

Rationale:

- A malformed NIN is a data-entry error the staff member can fix
  immediately. Deferring it to a queue wastes the fix opportunity.
- Storing a malformed NIN pollutes the record. A future L3 check
  would fail on a NIN that was never going to pass.
- Regulatory: a SACCO cannot claim to know a member whose NIN is
  obviously wrong.

The UI must therefore validate the NIN **client-side** as well, so
the staff member sees the error before submitting. The server-side
check is the authoritative one; the client-side check is a
convenience.

### D6 — NIN is optional unless the tenant's policy requires it

`TenantConfig.settings.kyc_requirements.nin_required` (default
`true`) controls whether a NIN is required for the
`pending_kyc → active` transition.

If `nin_required = true`:

- A member can be created with `status = 'draft'` or
  `'pending_kyc'` without a NIN.
- The `pending_kyc → active` transition is refused if `nin_enc`
  is NULL.

If `nin_required = false`:

- The member can reach `active` without a NIN.
- The NIN field is still available if the tenant wants to collect
  it later.

This is a tenant-level choice, not a platform-level one. Some
SACCOs serve members who do not yet have a NIN (a real situation
in Uganda for younger adults and for refugees). Forcing NIN
collection in those cases would exclude legitimate members.

The default is `true` because UMRA-regulated SACCOs are expected to
collect it.

### D7 — Duplicate NIN is a hard block within a tenant

Before a NIN is written, the service computes
`blind_index(nin, tenant_id)` and checks for an existing member
with the same `nin_hash` in the same tenant.

- If a match is found and the member is not soft-deleted: reject
  with `duplicate_nin`.
- If a match is found and the member is soft-deleted: still reject.
  A soft-deleted member may be restored; their NIN must remain
  reserved.
- Across tenants: no check is possible, and none is wanted. The
  blind index key is per-tenant (ADR-0006), so two tenants cannot
  correlate their members' NINs even if the same person is a
  member of both.

The error message on the UI names the existing member (by
`member_no` and full name, no NIN displayed) so the staff member
knows who to merge with.

### D8 — NIN is stored encrypted, not plaintext, not hashed-only

The storage pattern is the one defined in ADR-0006:

- `nin_enc BYTEA` — `pgp_sym_encrypt(nin, per_tenant_key)`.
- `nin_hash CHAR(64)` — `HMAC-SHA256(per_tenant_key, normalized_nin)`.

Both are written together. A row with `nin_enc` and no `nin_hash`
(or vice versa) is invalid; the service writes both or neither.

Rationale for storing ciphertext (not just the hash):

- A SACCO staff member with `members.pii.read` must be able to
  display the NIN to the member, on a form, in a statement, or
  on a regulatory return.
- A future NIRA re-verification needs the plaintext NIN; a hash
  cannot be sent to NIRA.
- The ciphertext is useless without the key. A stolen database
  dump contains no readable NINs.

Rationale for storing the blind index (not just ciphertext):

- Equality lookup by NIN must be fast. Decrypting every row to
  compare is O(n).
- Duplicate detection (D7) needs the index.
- The blind index cannot be reversed into a NIN, even with the
  per-tenant key (it is a keyed hash, not encryption).

### D9 — NIN never appears in logs, audit, or telemetry

Every layer must redact the NIN:

- **Audit log.** `nin_enc` and `nin_hash` are in `SKIP_FIELDS` in
  `app/core/security/audit.py`. The audit row records *that* the
  NIN changed, not the values.
- **Structured logs.** A `logging.Filter` redacts any key matching
  `nin`, `nin_enc`, `nin_hash` in the log record's extra data.
- **Error messages.** A `ValidationError` about a malformed NIN
  includes the length and prefix, not the value.
- **Templates.** A template that renders a NIN must check
  `current_user.has_permission("members.pii.read")`. The base
  template includes a `mask_nin` Jinja filter that returns the
  masked form. Templates that need the raw form use a
  dedicated `show_nin` macro that logs a debug message when a
  user without permission somehow renders it (defence against a
  template bug).
- **URLs.** The NIN is never a URL parameter. Search by NIN uses
  the blind index in the request body or query string, and the
  value is not echoed back in pagination links.
- **Sentry / OpenTelemetry.** The default serializer must be
  configured to drop `nin_enc` and `nin_hash` from breadcrumbs.
  A configuration item, not a code path, but it is part of this
  ADR's scope.

---

## Consequences

### Positive

- **Fast registration.** A member is saved in milliseconds; NIRA
  verification happens in the background. A NIRA outage does not
  stop business.
- **No schema change in Phase 8.** The four NIRA columns exist
  from Phase 2. Phase 8 adds a Celery task, not a migration.
- **Clear audit story.** Every NIN change is audited; the value
  itself is never written to the audit log; the verification
  timestamp and status are on the member row.
- **Regulatory-friendly.** The format check catches typos
  immediately; the existence check (Phase 8) provides the
  authoritative record.
- **Tenant-configurable.** A SACCO that cannot collect NINs (e.g.,
  due to a refugee population) can set `nin_required = false`
  without breaking the platform.
- **Consistent with ADR-0006.** The NIN uses the pgcrypto plus
  blind-index pattern exactly as specified. No new mechanism.

### Negative

- **Two-phase verification.** A member is `active` before NIRA has
  confirmed them. If NIRA later says the NIN is invalid, the SACCO
  has been lending to an unverified member. Mitigation:
  - The UI shows a "pending verification" badge on the member's
    profile until NIRA answers.
  - Phase 4 will gate loan disbursement on NIRA verification for
    members with `nin_required = true`. This is a Phase 4 concern,
    not Phase 2, but the field is available.
  - The SACCO's by-laws can require staff to await verification
    before activating a member.
- **Four "always NULL" columns in Phase 2.** Code that queries
  members may need to handle NULL. Minor. The columns are
  documented as reserved.
- **The regex is a heuristic.** A NIN that matches the format may
  not correspond to a real person. L1 catches typos, not fraud.
  L3 is the real check.
- **Checksum (L2) may never exist.** If NIRA publishes one, adding
  it is a service change, not a schema change. Until then, L1 is
  all we have.

### Neutral

- The `nira_verified_name` column stores the name NIRA returned,
  which may differ from the member's name in the SACCO's records.
  This is expected (name changes, transliteration differences) and
  is recorded for reconciliation, not auto-merged.
- The NIN's association with a specific device or IP is not
  recorded. If a future investigation needs that, it is available
  in the audit log via `request_id` correlation.

---

## Alternatives rejected

### A. Store the NIN in plaintext

Rejected. Violates ADR-0006 and the DPA 2019. A single database
dump would expose every member's NIN.

### B. Store only the blind index, not the ciphertext

Rejected. Loses the ability to display the NIN to a member or a
regulator, and prevents future NIRA re-verification.

### C. Call NIRA synchronously during member save

Rejected. A NIRA outage stops member registration. Latency of the
API (seconds, sometimes tens of seconds) makes the save feel slow
to the staff member. Also, a duplicate NIN check against NIRA is
not what NIRA's API is for; the platform's own blind index is the
right mechanism.

### D. Verify NIN before writing the member row

Rejected. Same problem as C, plus it creates a transaction that
holds a database connection open across a network call — a
known anti-pattern.

### E. Skip NIN entirely in Phase 2; add it in Phase 8

Rejected. Phase 2 is where KYC lands. A KYC process without a NIN
is not KYC. The schema must be right from the start.

### F. Add the NIRA columns in Phase 8, not Phase 2

Rejected. A migration that adds six nullable columns to a
populated `members` table is a table-locking operation. Reserving
the columns now costs nothing.

### G. Use a NIN library (e.g., a published `nin-validator`)

Rejected. No maintained Python library validates Uganda NINs.
The format is simple enough to inline. If a library appears and
matures, the regex can be replaced by a library call without
changing the service's interface.

### H. Checksum verification now, format later

Rejected. NIRA does not publish a checksum. Implementing one
without the authority's specification would create false
rejections. A checksum that later turns out to be wrong is worse
than no checksum.

### I. Store the NIN as a `BIGINT` (strip letters)

Rejected. The prefix `CM`/`CF` encodes the holder's sex, which is
relevant for some regulatory returns. Stripping it loses that
information. Also, a 14-character alphanumeric string does not fit
in a `BIGINT` in general.

### J. Gate `members.write` on the NIN being present

Rejected. The spec (section 3.1) allows `draft` and `pending_kyc`
members, which may not have a NIN yet. Gating at write time would
make bulk import impossible for records that arrive without a NIN.

### K. Retry NIRA on every request until verified

Rejected. Hammers the API. The Celery task with backoff is the
right pattern.

---

## Implementation snapshot

Files affected in Phase 2:

| File | Role |
|---|---|
| `app/tenants/members/models.py` | `Member` gains `nin_enc`, `nin_hash`, `nira_verified_at`, `nira_verified_name`, `nira_verification_status`, `nira_verification_reason` |
| `app/tenants/members/services/kyc_service.py` | `verify_nin(nin)` — L1 only in Phase 2 |
| `app/tenants/members/services/member_service.py` | Duplicate-NIN check before save; encryption on save |
| `app/core/security/audit.py` | `nin_enc`, `nin_hash` in `SKIP_FIELDS` |
| `app/logging.py` | Redaction filter for `nin*` keys |
| `app/core/templates/` | `mask_nin` Jinja filter |
| `migrations/versions/0012_members.py` | The six columns; `CHECK` on `nira_verification_status` |
| `tests/security/test_field_encryption.py` | NIN round-trip; blind index determinism per tenant |
| `tests/integration/test_members_crud.py` | L1 accept/reject; duplicate block; masked vs full display |

`KycService.verify_nin` in outline:

    class KycService:
        NIN_PATTERN = re.compile(r"^(CM|CF)[A-Z0-9]{10}[A-Z0-9]{2}$")

        @classmethod
        def verify_nin(cls, nin: str) -> tuple[bool, str | None]:
            """L1 format check. Returns (ok, reason)."""
            if not nin:
                return False, "nin_missing"
            normalized = nin.strip().upper().replace(" ", "")
            if not cls.NIN_PATTERN.match(normalized):
                return False, "invalid_format"
            return True, None

The service does not encrypt. Encryption happens in
`MemberService`, using `app.core.security.crypto`. The separation
is deliberate: `KycService` is a pure validator and unit-testable
without a database.

Files affected in Phase 8:

| File | Role |
|---|---|
| `app/tenants/members/services/nira_client.py` | New — the NIRA HTTP client |
| `app/tenants/members/tasks.py` | New — `verify_nin_with_nira(member_id)` |
| `app/tenants/members/services/kyc_service.py` | Adds `verify_nin_existence(nin, name)` |
| `app/tenants/members/templates/members/detail.html` | NIRA verification badge |

No migration in Phase 8. That is the point of D4.

Verified at Phase 2 sign-off:

- `CM1234567890AB` passes L1.
- `cm 1234 5678 90ab` normalises to `CM1234567890AB` and passes.
- `XX1234567890AB` fails with `invalid_format`.
- `CM123456789` (13 chars) fails with `invalid_format`.
- `CM1234567890123` (15 chars) fails with `invalid_format`.
- Two members in the same tenant with the same NIN: second is
  rejected with `duplicate_nin`.
- Two members in different tenants with the same NIN: both
  succeed, because the blind index uses a per-tenant key.
- A member with `nin_enc` populated has `nira_verified_at` NULL
  and `nira_verification_status` NULL.
- The audit row for a member insert has no `nin_enc` value in
  `old_value` or `new_value`.

---

## Revisit criteria

This decision should be revisited if:

- **NIRA publishes a checksum algorithm.** Add L2 to
  `KycService.verify_nin`. No schema change.
- **NIRA publishes its API.** Wire the client (Phase 8). No
  schema change, by design.
- **NIRA's response format requires more state** (e.g., a
  transaction ID for dispute resolution). Add a column; this is
  an additive migration on a table with a known, small number of
  rows per tenant.
- **The `nin_required` default of `true` becomes inappropriate**
  for a majority of tenants. Revisit the platform default; the
  per-tenant setting is unchanged.
- **A regulator requires synchronous NIRA verification at
  registration.** Rejected alternative C would be revisited; the
  trade-off would be revisited with UMRA first.

None of these is on the roadmap.

---

## References

- `docs/04_functional_spec_sacco.md` section 6.2 — the source
  spec
- `docs/25_phase2_plan.md` section 3 decision 2
- `docs/06_data_model.md` — schema reference
- `docs/08_security.md` — PII handling rules
- `docs/03_domain_glossary.md` — NIN, NIRA definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0020 — member numbering (the NIN is not the primary
  identifier)
- ADR-0023 — member status workflow (the NIN gates `pending_kyc →
  active` when required)
- `app/core/security/crypto.py` — `blind_index`, `encrypt_sql`,
  `decrypt_sql`
- Uganda Data Protection and Privacy Act, 2019
- UMRA Tier-4 SACCO regulations
- NIRA public documentation on the NIN format