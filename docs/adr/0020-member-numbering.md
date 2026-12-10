# ADR-0020: Member Numbering

- **Status:** Accepted, to be implemented in Phase 2
- **Date:** Phase 2 planning
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:**
  - ADR-0006 (pgcrypto plus blind index for field-level encryption) —
    unrelated decision, but the two ADRs interact at the member
    identity layer
  - ADR-0014 (invoice numbering) — the pattern this decision follows
  - ADR-0021 (NIN validation) — downstream; the NIN is not used as
    the member's primary identifier
  - ADR-0023 (member status workflow) — the member number is
    assigned at `draft` creation and never changes
  - `docs/04_functional_spec_sacco.md` section 4 — the spec this
    decision formalises
  - `docs/25_phase2_plan.md` section 3 decision 1

---

## Context

Every SACCO identifies its members by a number. The number appears
on the member's passbook, on their membership card, in the SACCO's
ledgers, in correspondence, and in conversations between staff and
members. It is the member's public identifier: short enough to say
aloud, stable enough to reference across decades, and unique enough
that staff do not confuse one member with another.

Phase 2 introduces the `members` table. Every row needs a
`member_no`. Three design questions must be settled before the
migration is written:

1. **What format?** Numeric only, alphanumeric with a prefix, or a
   UUID?
2. **What scope of uniqueness?** Global across all tenants, or
   per tenant?
3. **What cadence?** A continuous sequence, or one that resets each
   year?

The answers affect the column type, the unique constraint, the
generator service, and — most subtly — whether tenants can infer
each other's size from their own numbers.

### Constraints

- The number must be **human-readable**. Members and staff read it
  aloud and write it by hand.
- The number must be **stable**. It is assigned once and never
  changes, even if the member is renamed, transferred between
  branches, or re-verified.
- The number must be **opaque**. A tenant must not be able to infer
  another tenant's member count from the numbers it sees.
- The number must be **sortable**. A list of members ordered by
  `member_no` should be chronological, not lexical.
- The number must be **generatable atomically**. Two concurrent
  registrations must not collide.
- The number must tolerate **manual assignment** for bulk import of
  existing records, without breaking the generator.

### What the spec already says

`docs/04_functional_spec_sacco.md` section 4 proposes:

    MBR-YYYY-NNNNNN

and enumerates the properties: unique per tenant, sequential within
a tenant and a year, immutable, never reused. This ADR ratifies that
proposal as a decision, documents the alternatives, and records the
concurrency and override rules.

---

## Decision

### D1 — Format: `MBR-YYYY-NNNNNN`

A member number is exactly fifteen characters:

    MBR-2026-000001
    ^^^  ^^^^ ^^^^^^
     |    |      |
     |    |      +-- six-digit zero-padded sequence, resets each year
     |    +--------- four-digit year of registration
     +-------------- literal prefix identifying a member number

- `MBR` — literal, uppercase, unlocalised.
- `YYYY` — the four-digit year of the member's registration
  (`joined_at`, not the row's `created_at`, though the two are
  almost always the same).
- `NNNNNN` — zero-padded sequence within the tenant and year,
  starting at `000001` for the first member of that year.

Examples:

    2026-01-15 registration  →  MBR-2026-000001
    2026-01-15 registration  →  MBR-2026-000002
    2026-03-04 registration  →  MBR-2026-000007
    2026-12-31 registration  →  MBR-2026-000918
    2027-01-02 registration  →  MBR-2027-000001

### D2 — Uniqueness is per tenant

The database constraint is:

    UNIQUE (tenant_id, member_no)

Two tenants may each have a member numbered `MBR-2026-000001`. That
is correct and intended. The number is meaningful within a tenant's
records, not on the platform as a whole.

Forcing global uniqueness would:

- Require a global sequence that becomes a write bottleneck and a
  cross-tenant coordination point.
- Leak aggregate platform activity: tenant A could estimate tenant
  B's total member count by how much its own number jumps between
  registrations.
- Violate the isolation principle: one tenant's data should not
  influence another tenant's identifiers.

### D3 — Sequence resets each year

`NNNNNN` starts at `000001` on the first registration of each
calendar year and increments from there. It does not continue
across years.

Rationale:

- A yearly reset keeps numbers short. `MBR-2026-000001` is easier
  to say than `MBR-000000000001`.
- It aligns with how SACCOs already speak: "the 2026 intake", "the
  2027 members".
- Six digits per year is enough for 999,999 members per tenant per
  year, which is far beyond any SACCO's needs.

The year boundary is the SACCO's local calendar year, not UTC. The
generator uses the date in the tenant's configured timezone
(`TenantConfig.timezone`, default `Africa/Kampala`). A registration
at 2026-12-31 23:30 Kampala gets `MBR-2026-xxxxxx`, even if UTC has
already rolled over.

### D4 — Immutable and never reused

Once assigned, a member number never changes. A soft-deleted
member's number remains reserved and is not recycled.

Rationale:

- Members refer to their number for life. A number that changes is
  not an identifier.
- A soft-deleted member may be restored; their original number
  should still be theirs.
- The audit log records the number at time of every action. A
  changing number would make historical records ambiguous.

### D5 — Generation is atomic per tenant and year

`MemberNumberService.next(tenant_id, year)` returns the next number
for the tenant and year. Its logic:

1. Query the highest existing `member_no` for the tenant matching
   `MBR-<year>-%`, ordered descending.
2. If a row is found, increment the trailing six digits.
3. If no row is found, start at `000001`.
4. Return the candidate number.

The candidate is not reserved; it is only a proposal. The
`UNIQUE (tenant_id, member_no)` constraint is the authoritative
guard. If two concurrent calls produce the same candidate, one
insert succeeds and the other raises `IntegrityError`. The service
retries up to three times.

This matches the pattern established for invoice numbering in
ADR-0014. Three retries is enough in practice: collisions are rare
and the retry interval is sub-millisecond.

For very high-volume tenants (a Phase 3+ concern), the retry
approach can be replaced with a per-tenant Postgres sequence or a
`SELECT ... FOR UPDATE` row lock on the last member. Neither is
necessary at Phase 2 volumes.

### D6 — Manual override is permitted at import time

Bulk import may supply an existing `member_no` for each row. This
is necessary when a SACCO is migrating from a paper ledger whose
numbers do not follow the platform's format.

Rules:

- The supplied number must be unique within the tenant. Duplicate
  numbers in the file, or against existing members, are rejected
  row by row.
- The supplied number must match the format `MBR-YYYY-NNNNNN`. A
  number that does not match is rejected with a specific error the
  operator can see in the import preview.
- A SACCO whose existing numbers use a different scheme (e.g.,
  `00042`, `KLA/2020/117`) has two options:
  1. Migrate their numbers to the platform format during the
     import. This is the recommended path.
  2. Retain their old numbers in a separate field. The
     `members.legacy_member_no` column is added for this purpose
     (nullable, not unique, not indexed beyond the row's B-tree).

The generator ignores manually-assigned numbers when computing the
next sequence. It queries the highest number matching the format
pattern; a legacy number stored in `legacy_member_no` does not
affect it.

### D7 — Column definition

    member_no        VARCHAR(15)  NOT NULL
    legacy_member_no VARCHAR(40)  NULL

Unique: `(tenant_id, member_no)`.
Index: `(tenant_id, member_no)` (covered by the unique constraint).

The 15-character width is exact: `MBR-` (4) + `YYYY` (4) + `-` (1)
+ `NNNNNN` (6) = 15.

### D8 — Display and input

- Display: always the full number. No abbreviation.
- Input (search): accept the full number, or a prefix
  (`MBR-2026-`), or the trailing digits. The search service
  normalises the input and matches against the prefix index.
- Case: uppercase only. Input is normalised to uppercase before
  validation. Lowercase input is accepted and normalised.
- Whitespace: trimmed.

---

## Consequences

### Positive

- **Human-readable.** A staff member can write the number on a
  form, read it to a colleague over the phone, and find the member
  by it.
- **Stable.** The number never changes.
- **Sortable.** `ORDER BY member_no` is chronological. The list of
  members is naturally ordered by registration.
- **Non-leaky.** Tenants cannot infer each other's size or
  activity from their own numbers.
- **Consistent with the rest of the platform.** The pattern
  mirrors invoice numbering (ADR-0014). Developers who know one
  know the other.
- **Bulk-import friendly.** SACCOs with existing schemes can
  migrate their numbers or retain them in a separate column.
- **Race-safe.** The unique constraint is the guard; retry is
  cheap.

### Negative

- **Slightly complex generator.** The service has to query the
  highest existing number for the tenant and year, and it has to
  handle retries. A UUID would be trivial by comparison. The
  human-readability requirement justifies the complexity.
- **Two unique identifiers.** Every member has an internal `id`
  (the PK) and an external `member_no`. Both must be handled
  correctly. This is the same duality as invoices (ADR-0014) and
  tenants (`id` + `slug`). It is well-understood.
- **Year boundary is timezone-sensitive.** Getting the year wrong
  by one produces a `MBR-2025-xxxxxx` or `MBR-2027-xxxxxx` number
  for a late-December or early-January registration. Tested
  explicitly in `tests/integration/test_members_crud.py`.
- **Six digits is a finite budget.** A tenant registering more
  than 999,999 members in one year would exhaust the sequence.
  This is not a realistic concern at any tier the platform targets.
  If it ever becomes one, the sequence widens to eight digits and
  the column widens to `VARCHAR(17)` — a one-migration change.
- **The format encodes the year.** A member's number tells you
  when they joined. Some SACCOs may consider this sensitive. It is
  not: the member's join date is visible on their profile anyway,
  and the number reveals nothing about other members.

### Neutral

- The 15-character width is fixed. Changing the format later means
  a data migration that rewrites every `member_no`. Not planned;
  the format is frozen.
- The `MBR` prefix is not configurable per tenant. A tenant that
  wants a different prefix gets the `legacy_member_no` escape
  hatch instead.
- The member number is not used in URLs. Routes use `id`
  (`/members/<id>`), not `member_no`. This avoids leaking the
  number through referrer headers and allows the number to be
  displayed without being an API identifier.

---

## Alternatives rejected

### A. UUID member numbers

`MBR-a1b2c3d4-...`

Rejected. Unreadable in conversation, on paper, and in support
tickets. Violates the human-readability constraint.

### B. Numeric only, no prefix

`000001`, `000002`, ...

Rejected. The number becomes indistinguishable from other numbered
documents (receipts, loan numbers, teller slips) when scanned or
printed. The prefix is a small cost for disambiguation.

### C. Global sequence across all tenants

`MBR-000000000001`, `MBR-000000000002`, ...

Rejected. Leaks aggregate platform activity. Requires a global
sequence, which is a write bottleneck and a cross-tenant
coordination point.

### D. No year reset

`MBR-000001` continuing indefinitely, or `MBR-2026-000001`
continuing into 2027 as `MBR-2026-000919`.

Rejected. The first form grows to many digits and becomes hard to
read. The second form is confusing: a member joining in 2027 has a
2026 in their number.

### E. Random alphanumeric identifier

`MBR-7K2P-9QM4`

Rejected. Human-readability is worse: similar characters are easy
to confuse (0/O, 1/I/l), and the number cannot be spoken reliably
over a phone.

### F. Reuse numbers after soft delete

Rejected. Reserved numbers give members confidence that the number
is theirs for life, and they prevent an auditor from later finding
two different members with the same number in historical records.

### G. Postgres `SEQUENCE` per tenant per year

A dedicated sequence object for each `(tenant, year)`.

Rejected at Phase 2 scale. Thousands of sequences are unwieldy to
manage, and the unique-constraint-with-retry pattern is simpler. If
a single tenant ever needs > 1,000 registrations per second, this
alternative becomes attractive and can be adopted without changing
the format or the column.

### H. Store only the sequence, compute the year from `joined_at`

Store `member_seq` as an integer; render `member_no` as a computed
column.

Rejected. `member_no` is immutable and `joined_at` may be edited
(correcting a typo). A computed number would change if the date
changed, violating immutability. Storing the full string is
correct.

### I. Use NIN as the member number

Rejected. NIN is sensitive PII (ADR-0006); using it as the primary
member identifier would:

- Put a sensitive value in every log line, URL, and audit row.
- Break for members who have no NIN yet.
- Break for foreign nationals.

The NIN is stored encrypted and indexed by blind hash, separate
from the member number.

---

## Implementation snapshot

Files affected (all to be created in Phase 2):

| File | Role |
|---|---|
| `app/tenants/members/models.py` | `Member.member_no`, `Member.legacy_member_no` |
| `app/tenants/members/services/member_number_service.py` | `next(tenant_id, year=None)` and helpers |
| `migrations/versions/0012_members.py` | Column, unique constraint, index |
| `tests/integration/test_members_crud.py` | Numbering, retry, year boundary, override |
| `docs/04_functional_spec_sacco.md` section 4 | The spec this ADR formalises |
| `docs/06_data_model.md` section 2 | Updated with the `members` table |

`MemberNumberService.next` in outline:

    class MemberNumberService:
        PREFIX = "MBR"
        PATTERN = re.compile(r"^MBR-(\d{4})-(\d{6})$")

        @classmethod
        def next(cls, tenant_id, year=None):
            year = year or cls._tenant_year(tenant_id)
            prefix = f"{cls.PREFIX}-{year}-"

            last = (
                db.session.query(Member.member_no)
                .filter(
                    Member.tenant_id == tenant_id,
                    Member.member_no.like(f"{prefix}%"),
                )
                .order_by(Member.member_no.desc())
                .limit(1)
                .scalar()
            )

            if last is None:
                return f"{prefix}000001"

            m = cls.PATTERN.match(last)
            if not m:
                # Not our format; start fresh at 1.
                return f"{prefix}000001"
            n = int(m.group(2)) + 1
            return f"{prefix}{n:06d}"

        @classmethod
        def _tenant_year(cls, tenant_id):
            # Reads TenantConfig.timezone; defaults to Africa/Kampala.
            tz = cls._tenant_timezone(tenant_id)
            return datetime.now(tz).year

The caller (the member service) wraps `next` in a retry loop:

    for attempt in range(3):
        candidate = MemberNumberService.next(tenant_id)
        member.member_no = candidate
        try:
            db.session.add(member)
            db.session.flush()
            break
        except IntegrityError:
            db.session.rollback()
            if attempt == 2:
                raise MemberNumberError("could not allocate member number")

Verified at Phase 2 sign-off:

- Two members registered in the same tenant in the same year get
  sequential numbers.
- Two members registered in different tenants both get
  `MBR-2026-000001`.
- A member registered in a tenant whose timezone is
  `Africa/Kampala` on 2026-12-31 at 23:30 local time gets
  `MBR-2026-xxxxxx`.
- A member registered in the same tenant on 2027-01-01 at 00:30
  local time gets `MBR-2027-000001`.
- Imported legacy numbers are stored in `legacy_member_no` and do
  not affect the generator.

---

## Revisit criteria

This decision should be revisited if:

- **A tenant reaches 999,999 members in a single year.** Widen the
  sequence to eight digits and the column to `VARCHAR(17)`. A
  one-migration change; the format is otherwise identical.
- **Concurrent registration becomes common enough that retries
  are measurable.** Adopt the per-tenant per-year Postgres
  sequence (alternative G). The format does not change.
- **A regulatory requirement mandates a specific number format.**
  UMRA has not published one. If it does, a migration rewrites
  existing numbers; the immutability rule is relaxed by
  documented exception for that one release.
- **A tenant insists on retaining their legacy numbers as the
  primary identifier.** Extend the search to look in both
  `member_no` and `legacy_member_no`, and display the legacy
  number alongside the platform number. Does not require a
  format change.

None of these is on the roadmap.

---

## References

- `docs/04_functional_spec_sacco.md` section 4 — the source spec
- `docs/25_phase2_plan.md` section 3 decision 1
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — vocabulary
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0014 — invoice numbering (the pattern this decision follows)
- ADR-0021 — NIN validation (downstream)
- ADR-0023 — member status workflow (downstream)
- `app/platform/billing/services/invoice_service.py` —
  `_next_invoice_number`, the template for
  `MemberNumberService.next`