# ADR-0051: Data Subject Rights (DSR) Endpoints

- **Status:** Accepted (implemented 2026-11-03, commit ee5bf60)
- **Date:** Phase 9.2a planning (2026-11-03)
- **Deciders:** Architect, Tech Lead, Security Lead, Product Owner
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS) -- the RLS
    enforcement that makes a DSR endpoint tenant-safe
  - ADR-0006 (pgcrypto plus blind index) -- the encryption and lookup
    pattern this ADR reuses for the escrow table
  - ADR-0021 (NIN validation) -- the template for a PII-adjacent ADR
    with strict field-level policy
  - ADR-0022 (document storage layout) -- where S3-stored member
    documents live and how they are deleted
  - ADR-0023 (member status workflow) -- `exited` is the trigger for
    D11
  - ADR-0046 (regulatory returns) -- the Reg 33(1) 10-year retention
    obligation that anchors the escrow design
  - docs/08_security.md sections 6.5 (retention) and 6.6 (DSR)
  - docs/13_threat_model.md T13 (audit chain integrity) and T23
    (DSR abuse as evidence erasure)
  - Uganda Data Protection and Privacy Act, 2019
  - S.I. 51/2020 Reg 33(1) -- 10-year member-account retention

---

## Context

The Uganda Data Protection and Privacy Act, 2019 grants a data subject
three rights: access to their data, correction of that data, and erasure
of it. As a data controller, a SACCO must provide a mechanism for a
member to exercise these rights. As a SACCO, the same tenant is bound by
S.I. 51/2020 Reg 33(1) to keep member-account records for at least ten
years after the account closes.

These two obligations are structurally in tension. Erasure, read
literally, destroys the records that Reg 33(1) requires a SACCO to
retain. Retention, read literally, denies the erasure right entirely.
Both have real penalties behind them; neither can simply be ignored in
favour of the other.

The resolution is well established in the data-protection literature:
financial records are pseudonymized, not erased. The record survives --
the transaction lines, the balances, the loan schedule all remain
intact, with all foreign keys to the member unbroken -- but the
member identity attached to those records is replaced with a
placeholder. The data controller can no longer identify the member from
the retained records alone. The member has had their identity removed
from the controller day-to-day view. The regulator can still audit the
SACCO ledger.

This ADR formalizes that resolution for SACCO MIS.

---

## What exists today (verified 2026-11-03)

- **The member table carries PII in specific columns.**
  `first_name`, `middle_name`, `last_name`, `nin_enc`, `nin_hash`,
  `phone_enc`, `phone_hash`, `email`, `address`, `date_of_birth`,
  `gender`, plus `photo_doc_id` and `signature_doc_id` (foreign keys
  into `member_documents`).
- **Financial rows hold FKs to `member.id`.** `savings_accounts`,
  `savings_transactions`, `share_accounts`, `loan_applications`,
  `loan_transactions`, `loan_guarantors`, `journal_lines`, and
  several others. These FKs are what Reg 33(1) wants preserved.
- **`member_documents` rows hold metadata; the bytes live in S3.** The
  delete mechanism is in ADR-0022.
- **Consent log exists** (ADR-0050 via `consent_log` table). The
  consent trail survives erasure (it records that consent was given,
  not the PII content of the consent).
- **No DSR endpoints exist.** A repository-wide grep on 2026-11-03
  for `dsr|data_subject|right_to_access|right_to_erasure|export_member|delete_member`
  returned zero hits.
- **No pseudonymization helper exists.** Grep for
  `pseudonym|redact|mask_pii|anonymi[sz]` in `app/` returns only the
  SMS service response-body redactor, which is unrelated.
- **Member edit already covers correction.** `member_service.update`
  is the correction mechanism; no new endpoint is needed for DPA
  correction rights.
- **`members.status` includes `exited`.** Trigger for the auto-erasure
  path (D11).

---

## Decision

### D1 -- DSR = export + erasure. Correction is the existing member edit.

The three DPA 2019 rights map to three operations:

| Right | Operation | Where |
|---|---|---|
| Access | Export member data as JSON | New DSR endpoint (D3) |
| Correction | Edit member fields | Existing member edit route |
| Erasure | Pseudonymize PII, seal in escrow | New DSR endpoint (D4-D11) |

Correction already works. The ADR adds export and erasure.

### D2 -- Every DSR request is recorded in `member_dsr_requests`.

A new table records the fact that a DSR action was requested, who ran
it, when, and the outcome. This table is the primary audit artifact --
a compliance reviewer can answer "what DSR activity happened last
quarter?" without parsing the audit log.

    member_dsr_requests
      id                    BIGINT PK
      tenant_id             BIGINT FK (RLS)
      member_id             BIGINT FK members
      request_kind          VARCHAR(20) -- 'export' | 'erase'
      status                VARCHAR(20) -- 'pending' | 'completed' | 'rejected'
      requested_at          TIMESTAMPTZ NOT NULL
      requested_by_user_id  BIGINT     -- NULL for auto-trigger (D11)
      reason                TEXT       -- free-form, nullable for export
      completed_at          TIMESTAMPTZ
      escrow_id             BIGINT FK member_pii_escrow -- NULL for export

Added to `AUDITED_TABLES` in `app/core/security/audit.py`. Every DSR
request is therefore automatically captured by the hash-chained audit
listener -- no code path can bypass the audit.

Why a separate table and not just an audit_log row: the audit log is
global and hash-chained; querying it for "all DSR activity for tenant
X in Q3" requires walking and filtering. A dedicated table is
indexable on `(tenant_id, requested_at, request_kind)` and answers the
compliance query in one SELECT.

### D3 -- Export is staff-mediated, synchronous JSON.

The export is a `POST` route, not a `GET`. Reasons:

- **Audit.** A GET export would not write to `member_dsr_requests`
  (GET is nominally idempotent, but the export event itself is a
  state change in the eyes of a compliance reviewer). POST makes
  the intent explicit.
- **Access control.** Both export and erasure are gated by
  `members.pii.export` (export) or `members.pii.erase` (erasure) --
  fine-grained permissions.
- **No self-serve v1.** A member cannot trigger their own export
  from the portal. A staff member with the permission runs it.
  Rationale in Alternatives Rejected F.

Route: `POST /members/<int:member_id>/dsr/export`

Request: empty body (or `{"notes": "..."}`).
Response: `application/json` with body:

    {
      "exported_at": "2026-11-03T14:22:00Z",
      "member": {...},
      "next_of_kin": [...],
      "beneficiaries": [...],
      "savings_accounts": [...],
      "savings_transactions": [...],
      "share_accounts": [...],
      "share_transactions": [...],
      "loan_applications": [...],
      "loan_transactions": [...],
      "documents": [
        {"kind": "nin_card", "uploaded_at": "...", "download_url": "..."}
      ]
    }

The `documents` array contains signed URLs, not raw bytes -- the S3
presigner from ADR-0022 issues short-TTL URLs (5 min). The JSON itself
is written to the response body, not to disk.

The handler writes a `member_dsr_requests` row with
`request_kind='export', status='completed', requested_by_user_id=<staff>`.
The row insert triggers the audit listener; the resulting audit row
records the export event without capturing the exported content.

### D4 -- Erasure is pseudonymization, not row deletion.

Route: `POST /members/<int:member_id>/dsr/erase`

The member row is not deleted. Its PII columns are replaced per the
policy in D8, and a sealed escrow row is created (D5). Financial FKs
to `member.id` remain unbroken. `status` is set to `exited`.

Why not row deletion: every financial FK would either break
(`ON DELETE CASCADE` -- deletes ledger history, fails Reg 33(1)) or
need to become NULL (`ON DELETE SET NULL` -- loses the audit link from
ledger to member, which defeats the point of Reg 33(1)). Neither is
acceptable.

Why not soft-delete only (leave PII in place, just set a flag): that
is what `SoftDeleteMixin` already provides on `Member`, and it does
not satisfy the DPA erasure right. Soft-delete is the internal delete
mechanism (undo support, cascade control); erasure is the regulatory
operation that replaces PII with placeholders.

### D5 -- Erased PII is sealed in `member_pii_escrow` for 10 years.

A new table holds the PII content that was removed from the member
row, encrypted with the tenant key (ADR-0006 pattern).

    member_pii_escrow
      id                 BIGINT PK
      tenant_id          BIGINT FK (RLS)
      original_member_id BIGINT NOT NULL  -- not a FK; survives any future member hard-delete
      sealed_at          TIMESTAMPTZ NOT NULL
      retain_until       DATE NOT NULL
      pii_blob           BYTEA NOT NULL  -- pgcrypto(pgp_sym_encrypt(json, tenant_key))
      access_log         JSONB NOT NULL DEFAULT '[]'::jsonb
      CHECK (retain_until >= sealed_at::date + INTERVAL '10 years')

The `pii_blob` contains a JSON snapshot:

    {
      "first_name": "...", "middle_name": "...", "last_name": "...",
      "nin_enc": "<base64>", "nin_hash": "...",
      "phone_enc": "<base64>", "phone_hash": "...",
      "email": "...", "address": "...",
      "date_of_birth": "...", "gender": "...",
      "photo_s3_key": "...", "signature_s3_key": "...",
      "next_of_kin": [...], "beneficiaries": [...],
      "nira_verified_at": null, "nira_verified_name": null
    }

Encryption uses the per-tenant key established by ADR-0006. The
escrow row is tenant-scoped (RLS-strict). It is in `AUDITED_TABLES`
-- any ORM write to it lands in the hash chain.

Why retain at all: the DPA Article 17(3)(b) exception permits
retention where a legal obligation applies. Reg 33(1) is that
obligation. An UMRA inspection that names a specific member must be
answerable, and the SACCO must be able to disclose the original PII
under court order or regulatory compulsion. Escrow preserves that
answer while removing the PII from the day-to-day working view.

Why 10 years: Reg 33(1) minimum. The `retain_until` field records the
specific date per row so a retention job can purge escrow rows after
their window closes (that job is future scope, not this ADR).

### D6 -- Escrow access is gated by permission and fully audited.

Reading the escrow contents requires `members.pii.escrow.read` -- a
permission that is not granted to `tenant_admin` or `manager` by
default. Granting it is a platform-level decision per tenant (rare;
typically to a compliance-officer role if one exists).

Every read of an escrow row writes to its `access_log`:

    {
      "accessed_at": "...",
      "accessed_by_user_id": ...,
      "reason": "..."
    }

The `access_log` write triggers the audit listener. The chain records
the read event; the reason is captured in `new_value` (escrow reads
must have a written business reason -- the form field is required,
not optional).

Two purposes:

1. **Post-hoc accountability.** If PII of an erased member appears in
   an unwarranted context, the audit chain names the exact user and
   timestamp of the escrow read.
2. **Deterrent.** Knowing the escrow row is watched changes the cost
   calculus of an insider abusing the permission.

### D7 -- Financial records are not modified.

`savings_accounts`, `savings_transactions`, `share_accounts`,
`share_transactions`, `loan_applications`, `loan_transactions`,
`loan_guarantors`, `loan_schedule`, `journal_lines`,
`cash_movements`, `dividend_allocations` -- none of these rows is
touched by erasure. Their FKs to `member.id` survive. Their content
is unchanged. The Reg 33(1) obligation is preserved in full.

Corollary: any query joining financial data to `members` will find a
`Member` row whose `first_name = 'Former'` and `last_name = 'Member'`,
`nin_enc = NULL`, and so on. The financial view of the SACCO remains
correct and complete; only the identity attached to it is masked.

### D8 -- Per-field erasure policy.

Every PII column is either preserved, nulled, or replaced:

| Column | After erasure | Rationale |
|---|---|---|
| `member_no` | preserved | Primary identifier of the retained account records (ADR-0020); required by Reg 33(1) for traceability |
| `legacy_member_no` | preserved | Same |
| `first_name` | `'Former'` | Readable placeholder |
| `middle_name` | `NULL` | Nothing to preserve |
| `last_name` | `'Member'` | Readable placeholder |
| `nin_enc` | `NULL` | Erased; escrow holds the value |
| `nin_hash` | `NULL` | Erased; NULL allows a future re-registration of the same NIN |
| `phone_enc` | `NULL` | Erased |
| `phone_hash` | `NULL` | Erased; NULL allows a future re-registration |
| `email` | `NULL` | Erased |
| `address` | `NULL` | Erased |
| `date_of_birth` | `NULL` | Erased |
| `gender` | `NULL` | Erased |
| `photo_doc_id` | `NULL` | Referenced document is deleted (D9) |
| `signature_doc_id` | `NULL` | Referenced document is deleted (D9) |
| `status` | `'exited'` | Terminal status |
| `status_reason` | `'dsr_erasure'` | Machine-readable marker |
| `joined_at` | preserved | Not PII |
| `nira_verified_at` | `NULL` | The verified-name snapshot is PII |
| `nira_verified_name` | `NULL` | PII |
| `nira_verification_status` | `NULL` | Not PII, but meaningless without the NIN |
| `nira_verification_reason` | `NULL` | Same |

Rationale for first_name/last_name placeholders rather than NULL:
NULL breaks the `NOT NULL` constraint on those columns. Relaxing the
constraint on a live table is a separate migration; the placeholder
is cleaner and more informative in any downstream view that does not
check the erasure marker.

Note on uniqueness: `uq_members_tenant_nin_hash` is on
`(tenant_id, nin_hash)` with `nin_hash NOT NULL` implicitly permitted
to be NULL. Setting `nin_hash = NULL` releases the NIN, allowing the
same person to re-register later. This is the correct DPA behavior:
the SACCO no longer holds the NIN in its working set.

### D9 -- NextOfKin and Beneficiary rows are hard-deleted; documents
are deleted from S3.

- `next_of_kin` and `beneficiaries` carry PII with no financial FKs
  pointing at them. Cascade delete on the member relationship already
  exists (`cascade="all, delete-orphan"`). After the erasure
  operation nulls `photo_doc_id` and `signature_doc_id`, the rows
  are removed by cascade when the member relationship collections
  are cleared.
- `member_documents` rows matching the member are deleted. Their S3
  objects are deleted via the ADR-0022 storage helper. The delete
  is best-effort -- a failed S3 delete does not abort the
  transaction; the failure is logged and the escrow snapshot
  already preserves the PII content that the deleted document
  carried.

Rationale for hard-delete on next-of-kin / beneficiaries: these PII
records are pure DPA surface with zero retention justification. The
DPA erasure right applies to them in full. An escrow copy is kept
only for the benefit of the member-account retention audit (if UMRA
asks "who was this member next of kin?" the escrow row answers); the
working table is cleared.

### D10 -- The audit hash chain is preserved; visibility is gated by
permission, not deletion.

Historical `audit_log` rows capture the member pre-erasure data in
`old_value` and `new_value`. Those rows are not deleted -- doing so
would break the hash chain and destroy the integrity guarantee that
T13 verifies daily.

Instead, the visibility of PII-bearing audit rows is gated:

- The `audit.read` permission grants the audit viewer.
- The audit viewer route filters rows whose `entity='members'` and
  whose `entity_id` belongs to an erased member by adding an
  escrow-permission check: if the current user lacks
  `members.pii.escrow.read`, rows for erased members are hidden
  from the list (treated as not existing).
- The audit hash chain remains complete and verifiable. T13 daily
  verifier sees the rows. The viewer hides them from users who lack
  the escrow permission.

Rationale: destroying audit history to satisfy erasure violates the
audit-integrity invariant that T13 exists to protect. Hiding the PII
from unauthorized viewers satisfies the DPA erasure intent (the
controller cannot identify the member from the view) while preserving
the tamper evidence.

### D11 -- Trigger: staff-mediated request OR automatic 90 days after
`status = 'exited'`.

Two entry points:

1. **Staff-mediated.** Any user with `members.pii.erase` calls
   `POST /members/<id>/dsr/erase`. The route prompts for a written
   reason (required), confirms with a typed string `ERASE`, and
   writes a `member_dsr_requests` row with
   `requested_by_user_id = <staff>`.

2. **Automatic.** A daily Celery task (`app/tasks/dsr_tasks.py`,
   `batch` queue, 03:00 KLA) queries for members matching:
   `status = 'exited' AND status_changed_at + interval '90 days' <
   now() AND (SELECT COUNT(*) FROM member_dsr_requests WHERE
   member_id = <id> AND request_kind = 'erase' AND status =
   'completed') = 0`, then runs erasure for each with
   `requested_by_user_id = NULL, reason = 'auto_after_90_days'`.

The 90-day window matches `08_security.md` section 6.5 ("Member PII:
Until member exits + 90 days, then purged"). After 90 days,
automatic erasure is the policy default. A staff member can run
erasure earlier if the member requests it.

Why both: DPA requires the mechanism to be available (staff-mediated);
the retention policy requires the outcome to happen regardless of
staff action (auto). Staff-mediated alone would leave erasure forever
pending on tenants that forget; auto alone would leave erasure
available only after 90 days for members who request it early.

---

## Consequences

### Positive

- **DPA 2019 compliance.** All three data-subject rights are
  provided: export via D3, correction via existing member edit,
  erasure via D4-D11.
- **Reg 33(1) compliance preserved.** Financial FKs survive. The
  SACCO can answer an UMRA inspection that names a specific member
  (via escrow, D5) while day-to-day staff cannot identify the
  member from the retained records alone.
- **Audit integrity intact.** The hash chain is not broken. T13
  daily verifier continues to pass.
- **Insider threat mitigated.** T23 (DSR abuse as evidence erasure)
  is mitigated by requiring a written reason (D6) and by auditing
  every escrow read. An insider cannot silently erase a member to
  hide fraud.
- **Queryable compliance log.** `member_dsr_requests` answers "what
  DSR activity happened?" without walking the audit log.
- **Consistent with existing patterns.** Encryption, RLS, audit
  listener, permission gating, ADR-0022 S3 delete -- none is new.
  The ADR composes existing mechanisms.

### Negative

- **Two PII stores.** The working table and the escrow table.
  Retention-job maintenance must cover both. Mitigated by putting
  both tables in `AUDITED_TABLES` and by documenting the escrow
  retention window explicitly (`retain_until`).
- **Complex erasure flow.** A single-row UPDATE plus a single-row
  INSERT plus S3 deletes plus cascade deletes plus
  `member_dsr_requests` write -- the flow is not a one-liner.
  Mitigated by encapsulating the whole flow in a single
  `DsrService.erase(member_id, actor, reason)` service method with
  a transaction boundary.
- **Auto-erasure is destructive.** A member who exits (fraudulently
  or not) and returns 91 days later has no PII on file. The 90-day
  window is documented in section 6.5 and consistent with the
  policy; a tenant wanting a longer window can be accommodated
  later by making the window configurable. Out of scope for v1.
- **Escrow read requires a new permission.** Granting
  `members.pii.escrow.read` is a new operational procedure.
  Mitigated by documentation in the Phase 9.2a compliance
  checklist.

### Neutral

- The placeholder names ("Former Member") will appear in some
  reports and exports. Users will need to be told this is
  intentional.
- `status_reason = 'dsr_erasure'` is a machine-readable marker that
  a future feature could key on.
- Export document URLs are signed for 5 minutes. If a compliance
  officer requests an export and takes longer than 5 minutes to
  save it, some URLs will have expired. Acceptable; the officer
  re-runs the export.

---

## Alternatives rejected

### A -- Row delete with CASCADE

Rejected. Breaks Reg 33(1) (ledger rows would be deleted) and loses
the audit link from ledger to member.

### B -- Row delete with SET NULL

Rejected. Loses the audit link -- the ledger row exists but cannot
be tied to any member. Defeats the purpose of Reg 33(1) retention.

### C -- Soft delete only (current SoftDeleteMixin)

Rejected. Does not satisfy the DPA erasure right. `SoftDeleteMixin`
is the internal delete mechanism; erasure is the regulatory
operation. Both are needed.

### D -- Full erasure, no escrow

Rejected. A SACCO that cannot answer an UMRA inspection naming a
specific member -- because the member was erased -- fails a real
Reg 33(1) test. The escrow preserves that answer.

### E -- Erase audit_log rows too

Rejected. Breaks the hash chain. T13 would detect the chain break
(it is designed to catch exactly this). Instead, D10 gates
visibility via permission.

### F -- Self-serve erasure via the member portal

Rejected for v1. Two reasons. First, self-serve erasure means the
member triggers a destructive operation with no staff checkpoint --
a member who clicks the wrong button loses their PII, and staff
must ask them to re-register (with no NIN on file). Second, the
`members.pii.erase` permission gating staff-mediated erasure means
any insider abuse is captured in
`member_dsr_requests.requested_by_user_id`; self-serve would have
no such actor column. Self-serve export (read-only, less
destructive) is a Phase 10 or later item.

### G -- Escrow as a separate database, not a table in the same DB

Rejected. Adds operational complexity (second DB connection, second
backup, second failover concern) for a table that is small and
permission-gated. The encryption at rest in the same DB is
sufficient.

### H -- No permission gate on escrow, just audit

Rejected. The permission gate is what stops a curious staff member
from running `SELECT pii_blob FROM member_pii_escrow` and
decrypting. Audit alone is post-hoc; the permission is preventive.

### I -- Escrow access via a separate service, not a route

Deferred. A dedicated DSR console with a separate auth realm is a
nice future feature; not necessary for the compliance requirement.
The v1 route gated by `members.pii.escrow.read` is sufficient.

### J -- Automatic erasure immediately on exit, no 90-day window

Rejected. The 90-day window is the current policy in
`08_security.md` section 6.5. It matches the retention policy
statement, not the ADR choice. A future change to the policy would
be a separate amendment to section 6.5 and a change to the
auto-erasure cron threshold.

### K -- Store erased PII encrypted in the same members row, with a flag

Rejected. The row would appear to hold PII to any schema reader
(`nin_enc IS NOT NULL` would still be true), breaking the invariant
that financial rows joined to `members` see no PII post-erasure. The
escrow table separates concerns cleanly.

---

## Implementation snapshot

Files affected in Phase 9.2a:

| File | Role |
|---|---|
| `migrations/versions/00NN_dsr.sql` | New migration: `member_dsr_requests`, `member_pii_escrow` + RLS + indices |
| `app/tenants/members/models.py` | Add `MemberDsrRequest`, `MemberPiiEscrow` models |
| `app/tenants/members/services/dsr_service.py` | `DsrService.export`, `DsrService.erase`, `DsrService.read_escrow` |
| `app/tenants/members/routes.py` | Two new POST routes: `/members/<id>/dsr/export`, `/members/<id>/dsr/erase` |
| `app/tenants/members/permissions.py` | `MEMBERS_PII_EXPORT`, `MEMBERS_PII_ERASE`, `MEMBERS_PII_ESCROW_READ` |
| `app/tenants/members/templates/members/dsr_confirm.html` | Erasure confirmation page (typed-string confirm) |
| `app/tenants/audit/routes.py` | Extend `list_entries` to hide erased-member rows from users without `members.pii.escrow.read` |
| `app/core/security/audit.py` | Add `member_dsr_requests`, `member_pii_escrow` to `AUDITED_TABLES` |
| `app/tasks/dsr_tasks.py` | New module: `auto_erase_exited_members` daily task |
| `app/tasks/__init__.py` | Register the new task |
| `app/extensions.py` | Register the daily beat entry |
| `tests/integration/test_dsr.py::test_export_*` | Export payload shape, DSR request row, self-approval guard, unknown-member error |
| `tests/integration/test_dsr.py` | Erasure route tests: full field check, escrow populated, FKs preserved |
| `tests/integration/test_dsr.py` | Auto-erasure cron task test |
| `tests/security/test_dsr_escrow_permission.py` | Escrow read gated by permission; audit row captured |
| `docs/08_security.md` section 6.6 | Pointer to this ADR after implementation |

`DsrService.export` outline:

    def export(member_id, actor_user_id):
        member = Member.query.get_or_404(member_id)
        body = {
            "exported_at": utcnow().isoformat(),
            "member": serialize_member(member),
            "next_of_kin": [serialize_kin(k) for k in member.next_of_kin],
            "beneficiaries": [serialize_ben(b) for b in member.beneficiaries],
            "savings_accounts": [...],
            "savings_transactions": [...],
            ...  # 12 sections total per D3
        }
        MemberDsrRequest.create(member_id, "export", actor_user_id)
        return body

`DsrService.erase` outline:

    def erase(member_id, actor_user_id, reason):
        member = Member.query.get_or_404(member_id)
        if member.status == "exited" and has_escrow(member_id):
            raise DsrError("already_erased")
        snapshot = snapshot_pii(member)              # every field per D8
        escrow = MemberPiiEscrow.create(
            original_member_id=member.id,
            pii_blob=encrypt(json.dumps(snapshot), tenant_key),
            retain_until=today() + timedelta(days=3650),
        )
        delete_documents(member)                     # S3 + rows
        member.next_of_kin.clear()                  # cascade deletes
        member.beneficiaries.clear()                 # cascade deletes
        apply_erasure_policy(member)                 # D8 field by field
        member.status = "exited"
        member.status_reason = "dsr_erasure"
        db.session.flush()
        MemberDsrRequest.create(member_id, "erase", actor_user_id,
                                escrow_id=escrow.id, reason=reason)
        db.session.commit()

Verified at sign-off (test cases in test_dsr.py):

- After `erase`, `member.first_name == 'Former'`, `last_name == 'Member'`.
- `member.nin_enc IS NULL`; `member.phone_enc IS NULL`.
- `member_documents` for the member are gone; S3 objects deleted
  (mocked).
- `next_of_kin` and `beneficiaries` are gone.
- `savings_transactions` for the member accounts are unchanged (row
  count, sum, FK all preserved).
- `member_pii_escrow` has one row; `pii_blob` decrypts to the
  original PII.
- `member_dsr_requests` has one row with `request_kind='erase'`.
- The audit chain has a new row for the erasure; the chain verifies
  with T13 daily verifier.
- A user without `members.pii.escrow.read` cannot read the escrow
  row (403).
- A user with `members.pii.escrow.read` can read it, and the read
  writes to `access_log`.

---

## Revisit criteria

This decision should be revisited if:

- **The 90-day auto-erasure window needs to be tenant-configurable.**
  Add `TenantConfig.settings.dsr.auto_erase_days` with a default of
  90 and a floor of 90 (Reg 33(1) floor). Additive change.
- **A regulator requires the escrow to be deleted at the end of the
  retention window.** The `retain_until` field already records the
  date; a retention job that purges escrow rows past their window
  would be new scope.
- **Self-serve export becomes a product requirement.** A read-only
  variant with the portal session is a small addition; self-serve
  erasure stays out per Alternatives Rejected F.
- **NIRA integration (ADR-0021 Phase 8) lands.** The escrow snapshot
  must then also capture `nira_verified_at` and `nira_verified_name`.
  This ADR already includes those fields in the escrow blob.
- **A tenant requests a dedicated DSR console** (Alternative I).
  Additive; does not change the data model.

---

## References

- `docs/08_security.md` -- sections 6.5 (retention) and 6.6 (DSR)
- `docs/13_threat_model.md` -- T13 (audit chain integrity) and T23
  (DSR abuse as evidence erasure)
- `docs/06_data_model.md` -- schema reference
- `docs/04_functional_spec_sacco.md` -- member data model
- ADR-0002 -- multi-tenancy via RLS
- ADR-0006 -- pgcrypto + blind index (reused for escrow encryption)
- ADR-0020 -- member numbering (preserved through erasure)
- ADR-0021 -- NIN validation (the pattern this ADR follows for PII
  policy structure)
- ADR-0022 -- document storage (S3 delete mechanism used in D9)
- ADR-0023 -- member status workflow (`exited` is the trigger for
  D11)
- ADR-0046 -- regulatory returns (the Reg 33(1) 10-year obligation)
- `app/core/security/crypto.py` -- `blind_index`, `encrypt_sql`,
  `decrypt_sql`
- Uganda Data Protection and Privacy Act, 2019
- S.I. 51/2020 Reg 33(1)
---

## Revisions

### R1 — 2026-11-03 — Empty `compliance/` scaffold discovered on implementation

The "What exists today" evidence in this ADR was a content-grep for
`dsr|data_subject|right_to_access|right_to_erasure|export_member|delete_member`,
which correctly returned zero hits. It could not see empty files. On
implementation start, a filename-glob of `app/tenants/compliance/` found
16 zero-byte scaffold files dated 2026-10-09, including
`services/dsr_service.py`, `services/consent_service.py`,
`services/retention_service.py`, and `templates/compliance/dsr/{list,detail}.html`.

Resolution: DSR proceeds in `app/tenants/members/services/dsr_service.py`
per the Implementation Snapshot (routes are member-scoped; blueprint
co-location is the reason). `app/tenants/compliance/services/dsr_service.py`
is removed in the same commit as migration 0057. `retention_service.py`,
`consent_service.py`, and the DSR list/detail templates remain as
debt-registered stubs — retention maps to a real Phase 9.2a deliverable;
the templates anticipate the admin console deferred in Alternative I.

### R2 — 2026-11-03 — Migration ships as Python, not SQL

The Implementation Snapshot named `migrations/versions/00NN_dsr.sql`.
The repository has no `.sql` migrations — every Alembic revision is a
Python `.py`. Migration 0057 ships as
`migrations/versions/0057_dsr_and_escrow.py` with
`revision = "0057_dsr_and_escrow"` (21 chars, under the 32-char limit
from handoff §8). `down_revision = "0056_return_defn_filing_window"`.
No change to the ADR's substantive decisions.

### R3 — 2026-11-03 — Escrow uses app-wide key, not per-tenant key

ADR D5 said "encrypted with the tenant key (ADR-0006 pattern)" and
showed `pgcrypto(pgp_sym_encrypt(json, tenant_key))`. Reality:
`app/core/security/crypto.py` derives `_tenant_key(tenant_id)` as an
HMAC for blind-index lookup, but the pgcrypto passphrase is
`current_setting('app.enc_key')` — an app-wide key from
`ENCRYPTION_KEY` config, applied on every connection by
`_apply_rls_before_cursor_execute`. No per-tenant key separation
exists at the crypto layer for any column today (same posture as
`members.nin_enc`).

Escrow row isolation is enforced by RLS + `tenant_id`, not by a
separate key. Cross-tenant reads are blocked at the policy layer;
direct DB access with the app key can decrypt any tenant's escrow,
same as it can decrypt any tenant's `nin_enc`.

If per-tenant key separation becomes a requirement, that is a
migration to a new crypto helper — not a schema change here.

### R4 — 2026-11-03 — Four columns require NOT NULL relaxation

ADR D8 specifies NULL for `phone_enc`, `phone_hash`, `date_of_birth`,
and `gender` on erasure. Discovery on implementation: all four are
declared `nullable=False` on the `Member` model. Without relaxation,
the erase UPDATE raises a NOT NULL violation.

Resolution: migration `0058_member_pii_nullable` drops NOT NULL on
those four columns; the model declaration is updated in the same
commit. The four columns carry no invariant that requires NOT NULL
post-erasure — a NULL is the correct semantic value for erased PII.
Downgrade of 0058 fails hard if any erased member has NULL in these
columns; restore from escrow before downgrading.

### R5 — 2026-11-03 — Export financial sections deferred

ADR D3 lists 12 sections in the export payload. The financial-model
reads (savings, shares, loans) require their models to be inspected
first; `DsrService.export` is deferred to the next commit and will
land with the full payload. Not a change to the ADR contract — the
gap is visible in the commit history and tracked here so the ADR's
"What exists today" section stays honest about what has shipped.

### R6 — 2026-11-03 — Auto-erase uses `updated_at` as `status_changed_at` proxy

ADR D11 specifies the auto-erase predicate as
`status = 'exited' AND status_changed_at + interval '90 days' < now()`.
No `status_changed_at` column exists on `Member`; `TimestampMixin`
provides `updated_at` (set on every write, including the exit status
transition).

Resolution: the Celery task filters on `updated_at < now() - 90 days`.
This is a safe-but-imperfect proxy. Because the exit transition itself
is a write, `updated_at == status_changed_at` for any member that has
not been edited after exit. Any edit after exit pushes `updated_at`
forward, delaying erasure -- the safe direction (retention wins over
premature erasure).

If a future feature needs precise 90-day-from-exit timing (e.g. a
regulatory audit that insists on the exact interval), add a
materialized `status_changed_at TIMESTAMPTZ` column populated on
every status transition, and change the task filter to use it.

### R7 — 2026-11-03 — auto_erase_exited_members clears ambient contextvars

`auto_erase_exited_members` (ADR-0051 D11) runs in a Celery worker,
which has no ambient caller context. It explicitly `clear_all()`s
contextvars on entry (to enter a platform-admin context for tenant
enumeration) and on exit. This is correct for Celery but destructive
when the task is called synchronously from a context that already
holds a tenant contextvar — for example, from a request handler or a
test that is itself running inside a tenant scope.

Discovery on implementation: the first targeted test run showed that
`auto_erase_exited_members` erased the correct member (log:
`erased=1, skipped=0`) but the test's subsequent
`db_session.get(Member, ...)` returned `None`, because the caller's
tenant contextvar had been wiped and the RLS policy hid the row.

Resolution: the task is unchanged. Callers that invoke it
synchronously must re-establish a context after it returns:

  - **Test or script** calling the task directly: wrap post-task
    assertions in `set_platform_admin(True)` / `clear_all()`
    (cross-tenant read) or `tenant_context(tenant)` (single-tenant
    read).
  - **Route** that triggers the task from a request: not built in
    Phase 9.2a. If added later, wrap the call in a
    context-preserving shim.

If the pattern becomes common, a context-preserving decorator is the
right abstraction — but with one caller today, the discipline lives
in the call site.



### R8 — s90 close — DSR export tests landed and L554 reconciled

The Implementation Snapshot at L554 cited
`tests/integration/test_dsr_export.py` as "Export route tests".
No such file was created at implementation time; the gap was
tracked externally as residual "ADR-0051 L555 -- DSR export
untested."

s90 closed the residual. Four tests were added to
`tests/integration/test_dsr.py`:

- `test_export_payload_shape` -- asserts every D3 top-level
  key (`exported_at`, `member`, `next_of_kin`, `beneficiaries`,
  `documents`) plus one key per `_FINANCIAL_SECTIONS` entry;
  verifies the member sub-dict, kin/beneficiary/doc
  serialization, and presigned-URL passthrough.
- `test_export_writes_dsr_request_row` -- asserts a
  `MemberDsrRequest(request_kind="export", status="completed")`
  row is written with `requested_by_user_id` and
  `completed_at` populated.
- `test_export_refuses_self_approval` -- asserts ADR-0058 D4:
  `approver_id == actor_user_id` raises `DsrError` with the
  self-approval refusal message.
- `test_export_unknown_member_raises` -- asserts unknown
  `member_id` raises `DsrError("member_not_found")`.

The L554 reference was corrected in the same commit to name
the current test location. No change to any substantive ADR
decision; the behavior was already shipped at `ee5bf60`. The
residual was test-coverage-only, not implementation.
