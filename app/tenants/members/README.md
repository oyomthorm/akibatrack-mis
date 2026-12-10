# Tenants — Members

Member records and the KYC workflow. Introduced in Phase 2.

## Purpose

A *member* is a person who saves with, borrows from, and shares in
the SACCO. A member is not a *user* (a staff login) — see
`app/tenants/identity/`.

This module owns:

- The `members` table and the four related tables
  (`next_of_kin`, `beneficiaries`, `member_documents`).
- Member numbering (`MemberNumberService`, ADR-0020).
- KYC validation and policy (`KycService`, ADR-0021).
- Document upload and retrieval (`document_service`, ADR-0022).
- The status workflow (`MemberService`, ADR-0023).
- Bulk import from Excel (`import_service`).
- Member statements and membership cards (`statement_service`).

## Design decisions

See the ADRs:

| Decision | ADR |
|---|---|
| `member_no` format and generation | ADR-0020 |
| NIN validation and the NIRA slot | ADR-0021 |
| Document storage layout | ADR-0022 |
| Status workflow | ADR-0023 |

The functional spec is `docs/04_functional_spec_sacco.md`
sections 3-12. The phase plan is `docs/25_phase2_plan.md`.

## Models

| Model | Table | RLS | Notes |
|---|---|---|---|
| `Member` | `members` | strict | Tenant data |
| `NextOfKin` | `next_of_kin` | strict | Cascade with member |
| `Beneficiary` | `beneficiaries` | strict | Sum of shares = 100 |
| `MemberDocument` | `member_documents` | strict | Metadata only; file is in S3 |

All four inherit `TenantMixin`, `TimestampMixin`, and (where
applicable) `SoftDeleteMixin`.

## Routes

Prefix `/members`. Populated across Phase 2 Parts 2-9. See
`docs/25_phase2_plan.md` section 8 for the planned set.

## Permissions

See `permissions.py`.

- `members.read`
- `members.write`
- `members.delete`
- `members.import`
- `members.pii.read` — the only permission that unlocks unmasked
  NIN and phone.

## RLS

All four tables are in `TENANT_TABLES` in `app/conftest.py`. All
four use the standard strict policy (ADR-0002, ADR-0018).

## Audit

All four tables are in `AUDITED_TABLES` in
`app/core/security/audit.py`. `nin_enc`, `nin_hash`, `phone_enc`,
and `phone_hash` are in `SKIP_FIELDS` so PII never appears in an
audit snapshot.

## Services

| Service | Responsibility | ADR |
|---|---|---|
| `member_number_service` | Generate `member_no` | 0020 |
| `kyc_service` | Format validation; policy gate | 0021 |
| `member_service` | CRUD; status transitions | 0023 |
| `document_service` | Presign; metadata | 0022 |
| `import_service` | Excel parse; dry-run; commit | — |
| `statement_service` | Statement and card PDFs | — |

## References

- `docs/04_functional_spec_sacco.md` sections 3-12
- `docs/25_phase2_plan.md`
- `docs/06_data_model.md`
- `docs/07_multi_tenancy.md`
- `docs/08_security.md`
- ADR-0002, ADR-0006, ADR-0018, ADR-0020, ADR-0021, ADR-0022,
  ADR-0023