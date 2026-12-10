# Compliance Checklist

**Status:** Internally signed (R0) — external sign-off pending Phase 9.2b
**Effective date:** 2026-11-05
**Last revised:** 2026-11-05 (R0 — initial publication and internal sign-off)
**Owner:** Project lead, acting DPO delegate
**Review cadence:** On change; full review before each external audit

---

## 1. Purpose and scope

This document is the **project-level compliance sign-off artifact** for
Phase 9.2a. It is distinct from:

- **The per-PR §12 checklist** in `docs/08_security.md` — a reviewer
  aid for individual pull requests, not a project sign-off.
- **`docs/08_security.md` §10** — the design-time compliance mapping
  (requirement → control → where). That table answers "what controls
  exist." This document answers "have those controls been attested as
  operational, by whom, and on what evidence."
- **An external auditor's opinion** — Phase 9.2b brings in external
  review. This document is the internal attestation that precedes it.

Each row of §3 maps a regulatory requirement to a control, names the
specific evidence in the repository, and records the sign-off state.

**Status values:**

| Status | Meaning |
|---|---|
| `signed` | Control verified present and operating; evidence path exists; internally attested on the recorded date. |
| `signed — with caveat` | As above, but a specific sub-requirement is deferred. Caveat text is in the Notes column. |
| `n/a` | Requirement does not apply (control or evidence column explains why). |
| `pending — external` | Cannot be internally attested; depends on Phase 9.2b external engagement. |
| `pending — evidence verification` | Claimed in §10 but the evidence path could not be located; marked for follow-up. |
| `blocked` | Requires another item to close first. |

The **§4 internal sign-off** block records the act of signing at
Phase 9.2a close. **§5 external sign-off** lists what remains for
Phase 9.2b. **§6** records residual items and evidence-verification
notes.

---

## 2. Sign-off scope

Rows 2–14 are internally signed at Phase 9.2a close (13 rows). Row 11
is signed with a disclosed caveat. Row 1 is pending evidence
verification (see §6). Row 15 is `n/a` (PCI-DSS scope exclusion).
Rows 16–17 are external (Phase 9.2b).

The internal sign-off scope (rows 2–14) is what "compliance checklist
document signed off internally (not by external auditor)" means at
Phase 9.2a close (`docs/21_development_phases.md` §9.2a exit criteria).

---

## 3. Compliance checklist

| # | Requirement | Control | Evidence | Status | Signed | Notes |
|---|---|---|---|---|---|---|
| 1 | DPA 2019 — lawful basis | Consent log | *not located — see §6* | **pending — evidence verification** | — | §10 maps this to ADR-0050, but ADR-0050 is the portal/USSD/API ADR, not a consent log. See §6 row 1. |
| 2 | DPA 2019 — data minimization | Classification + field encryption | `docs/08_security.md` §6.1; `tests/security/test_field_encryption.py` | signed | §4 | |
| 3 | DPA 2019 — security of processing | Encryption, RLS, audit | `docs/08_security.md` §5, §6; `tests/security/test_rls_enforced.py`; `test_rls_invariants.py`; `test_rls_request_path.py` | signed | §4 | |
| 4 | DPA 2019 — breach notification (72h) | Runbook §1.1–§1.13 | `docs/14b_runbook_prod.md` §1 (`784acf2`+`c638e0c`) | signed | §4 | Dry-run remains external (row 17). |
| 5 | DPA 2019 — DSR (access, erasure, export) | `DsrService` | `app/tenants/members/services/dsr_service.py`; `app/tenants/members/models.py` (`MemberDsrRequest`, `MemberPiiEscrow`); `tests/integration/test_dsr.py`; ADR-0051 (`ee5bf60`) | signed | §4 | |
| 6 | DPA 2019 — sub-processor disclosure | Published register | `docs/33_subprocessors.md` (`c5e1989`) | signed | §4 | Contract execution is processor-relationship work, tracked in the register §6, not control-attestation. |
| 7 | UMRA — regulatory returns | Auto-generated Forms 1–7 + Return 8 | `docs/regulatory/umra-returns-source.md`; `tests/integration/test_regulatory_export_csv.py`; `test_regulatory_export_route.py` | signed | §4 | Returns 9/10 deferred per ADR-0046. |
| 8 | UMRA — capital adequacy | Provisioning and balance sheet | `tests/integration/test_trial_balance.py`; `test_sacco_balance_sheet_pipeline.py`; `test_sacco_liquidity_pipeline.py` | signed | §4 | |
| 9 | IFRS 9 — ECL staging | Provisioning engine | `tests/integration/test_loan_provision.py`; `tests/unit/test_reports_classification.py` | signed | §4 | |
| 10 | AML/CFT — monitoring | Transaction anomaly rules | ADR-0052 (`9513b42`); `app/core/anomaly/rules/data_rules.py`; `tests/unit/anomaly/test_rule_data.py` | signed | §4 | |
| 11 | AML/CFT — SAR | SAR-tag + export stub | ADR-0052 D10 | **signed — with caveat** | §4 | **Caveat:** SAR-tag and export exist; FIA form format deferred. See §6 row 11. |
| 12 | RLS / tenant isolation | Row-level security policies | `tests/security/test_rls_enforced.py`; `test_rls_invariants.py`; `test_rls_request_path.py`; `tests/integration/test_rls_group_tables.py`; `test_rls_member_otp.py`; `test_rls_platform_admin_branch.py`; `tests/integration/test_multi_tenant_isolation.py` | signed | §4 | |
| 13 | Audit hash chain | Hash-chained audit log + daily verify | `app/tasks/audit_verifier.py`; `app/tenants/audit/services/audit_verifier.py`; `tests/security/test_audit_chain_verifier.py`; `test_audit_hash_chain.py` | signed | §4 | |
| 14 | Retention floors | `RetentionService` | `tests/unit/compliance/test_retention_service.py` (7/7 cold-start verified); ADR-0054 (`919b537`) | signed | §4 | |
| 15 | PCI-DSS | Not applicable (no card data) | n/a | n/a | — | Scope exclusion; no card data flows through the platform. |
| 16 | Penetration test | External vendor | — | pending — external | — | Phase 9.2b — not started. |
| 17 | Breach runbook dry-run | Exercise §1.12 | `docs/14b_runbook_prod.md` §1.12 | pending — external | — | Blocked on pen-test procurement; realistic incident scenario required. |

---

## 4. Internal sign-off

*Internal attestation under `docs/21_development_phases.md` Phase 9.2a
exit criterion: "Compliance checklist document signed off internally
(not by external auditor)."*

**Signed by:** Project lead, acting DPO delegate
**Date:** 2026-11-05
**Version signed:** R0
**Location:** Kampala, Uganda
**Scope of sign-off:** rows 2–14 of §3 (12 rows `signed`), and row 11
`signed — with caveat`. Row 1 is **not signed** — it remains
`pending — evidence verification` (see §6 row 1). Row 15 is `n/a`.
Rows 16–17 are out of internal scope.

**Attestation.** The undersigned attests that each row marked `signed`
or `signed — with caveat` corresponds to a control verified operational
in the repository at commit `HEAD` on 2026-11-05, with evidence paths
as cited.

**Caveats recorded:** row 1 (evidence not located — §6); row 11 (SAR
FIA format deferred — §6).

---

## 5. External sign-off (Phase 9.2b)

Rows 16 and 17 cannot be internally attested. Additionally, an external
auditor or DPO review is expected to re-verify the internally signed
rows against independent evidence (log inspection, control testing,
interviews).

**Required before external sign-off:**

- **Row 16:** external penetration test procured, executed, findings
  remediated.
- **Row 17:** breach runbook dry-run exercised against a realistic
  incident scenario.
- **Row 1:** consent-log evidence located and either signed or resolved
  as out-of-scope with §10 corrected.

The external signature block below is reserved for the acting DPO or
auditor at Phase 9.2b close.

**Signed by:** _pending_
**Date:** _pending_
**Version signed:** _pending_

---

## 6. Residual items and evidence-verification notes

### Row 1 — lawful basis / consent log

`docs/08_security.md` §10 maps "DPA 2019 — lawful basis" to "Consent
log" at "Phase 8 (ADR-0050) -- done". However, `docs/adr/0050-phase8-
portal-ussd-api.md` is the portal, USSD, and staff API ADR — it does
not describe a consent log. Recon did not locate a consent-log module
in `app/`.

Closest partial matches, each insufficient:

- `app/tenants/loans/services/guarantor_consent_service.py` — loan
  guarantor consent, per-transaction, not DPA lawful basis.
- Platform signup consent references in `app/platform/admin/forms.py`
  — form-level consent, not a general consent log.

**This row is not signed.** It requires one of:

- **(a)** Evidence of a DPA lawful-basis consent log in a follow-up
  commit.
- **(b)** A correction to `docs/08_security.md` §10 acknowledging the
  gap.
- **(c)** A documented decision that "consent log" means consent events
  captured in the audit hash chain (row 13), with §10 label corrected.

**Owner:** project lead. **Target:** before external audit.

### Row 11 — SAR caveat

ADR-0052 D10 ships SAR-tag + export. The FIA form format is deferred.
Recorded as `signed — with caveat` to make the deferral visible to an
external auditor.

### Row 7 — UMRA returns 9/10 deferred

Per ADR-0046, Returns 9 and 10 are deferred. Forms 1–7 and Return 8
are in scope for this checklist.

### Stub documents

`docs/00_overview.md` and `docs/12_regulatory_mapping.md` are both
0-byte placeholders (per the debt register) and are not cited as
evidence in any row. A future revision may cite them when populated.

---

## 7. Revision log

| Rev | Date | Change | Author |
|---|---|---|---|
| R0 | 2026-11-05 | Initial publication and internal sign-off. 12 rows signed; 1 signed-with-caveat; 1 pending evidence verification; 1 n/a; 2 external-pending. | Project lead |