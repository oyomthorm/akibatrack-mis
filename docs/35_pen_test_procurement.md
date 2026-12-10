# Pen-Test Procurement Brief

**Status:** Draft for submission
**Effective date:** 2026-11-05
**Last revised:** 2026-11-05 (R0 — initial draft)
**Owner:** Project lead
**Scope of record:** `docs/13_threat_model.md` §7

---

## 1. Purpose

This document is a **procurement brief** — the request for proposal
against which a penetration-testing vendor is asked to quote.

It is not itself a Phase 9.2b deliverable. Phase 9.2b's deliverables
are: an external penetration test, a public status page, and external
compliance-checklist sign-off. Procurement is the **precursor** to the
first of those. The gate in `docs/00_resume_here.md` that read "do not
start any 9.2b item (pen test procurement not started)" is satisfied by
this brief existing — it is how procurement starts, not an item inside
9.2b.

The technical scope is defined in `docs/13_threat_model.md` §7. That
section is the **scope of record**. The tier lists below reproduce §7
verbatim for vendor convenience; if the two ever drift, §7 governs.

---

## 2. Scope — reproduced from `13_threat_model.md` §7

Prioritised by impact × current control weakness. Tier 1 is must-test;
Tier 2 should-test; Tier 3 if time allows. Exclusion list follows.

### 2.1 Tier 1 — must test

- **RLS enforcement across every tenant-scoped table**, including
  Celery task paths that run outside request context (T10).
  *Pre-verified 2026-11-03 — see §3.*
- **MoMo webhook signature verification and replay resistance**
  (T14, T15).
- **Platform admin context switch**: can it be triggered without
  `try/finally` by any reachable code path? (T11, T19).
- **AuthZ decorator coverage**: is any authenticated route reachable
  without a permission check? (T8).
  *Pre-verified 2026-11-03 — see §3.*

### 2.2 Tier 2 — should test

- **Session management**: cookie flags, session cap, Flask-Login
  protection behaviour under XSS (T7).
- **Audit log tamper-detection**: how visible is a modified audit row?
  (T13). *Pre-verified 2026-11-03 — see §3.*
- **Backup decryption**: are keys separated enough that a backup alone
  is insufficient? (T12).
- **Maker-checker bypass**: can a single admin complete both approval
  steps? (T20).

### 2.3 Tier 3 — if time allows

- **XSS in document upload serving path** (T5).
- ~~Open redirect on login (T9)~~ — closed 2026-11-03.
- **Return definition tampering via DB** (T22).
- **Period-close lock under concurrent transactions** (T21).

### 2.4 Excluded from v1 scope

- Infrastructure below the application tier.
- Provider-side penetration.
- Social engineering.

---

## 3. Pre-engagement state

Four T-series findings were closed in Phase 9.2a session 1 with in-repo
tests and code changes. Vendors should still probe each finding. The
distinction is **"first verification"** versus **"bypass hunting"**:
the baseline is strong; bypass discovery remains high-value.

| Threat | Control | Verification | Commit |
|---|---|---|---|
| T8  | Route authz decorator coverage | `tests/architecture/test_route_authz_coverage.py` — AST scan for four authz mechanisms; 55-entry exemption allowlist | `0eef308` |
| T10 | Celery task tenant isolation | `ContextTask.__call__` wraps body in `try/finally: clear_all()`; 2 regression tests confirm no tenant/platform_admin leak between tasks | `4776d2d` |
| T13 | Audit chain tamper detection | `app/tenants/audit/services/audit_verifier.py::verify_global_chain`; scheduled as daily Celery task; 5 tests cover empty/break/malformed/genesis/id-gap | `6983396` |
| T9  | Open redirect on login | No `next` parameter implemented anywhere in `app/`; all post-login redirects are literal `url_for()` targets | `538e9e8` |

---

## 4. Rules of engagement

- **Environment.** Staging only. No production testing without
  written per-day approval from the project lead. Production
  credentials are not provided.
- **Window.** Standard engagement is 5 business days of tester time.
  Longer engagements require a written extension request.
- **Notification.** Critical findings (CVSS ≥ 9.0, or any
  tenant-isolation bypass) are reported to the project lead within
  4 hours of discovery, before report compilation.
- **Escalation.** A single named contact on each side, exchanged at
  engagement kickoff. Out-of-hours contact for critical findings is
  available via the same channel.
- **Immediate stop.** Testers may halt the engagement at any point
  if a finding indicates active risk to a live tenant or to system
  integrity. Written notice within 4 hours of the halt.
- **Evidence handling.** All evidence (screenshots, request/response
  captures, exploited payloads) is delivered encrypted, keyed
  separately from the report, and destroyed on request after the
  retest window closes (see §9).
- **No destructive payloads.** SQL injection proof-of-concept is
  read-only. No DROP, TRUNCATE, or DELETE against any table without
  written authorisation per case.
- **No lateral movement outside scope.** If a finding suggests a
  path outside §2, report it; do not follow it.

---

## 5. Deliverables

- **Executive summary** — 1 page, business-language, CVSS-scored
  risk statement per Tier 1 finding.
- **Technical report** — one section per finding: title, CVSS 3.1
  vector, affected component, proof-of-concept, impact, remediation
  guidance.
- **Evidence pack** — screenshots, requests/responses, and any
  captured payloads, cross-referenced to finding IDs.
- **Remediation guidance** — per finding, actionable by the
  development team without further vendor input.
- **Retest of remediated findings** — within 30 days of the initial
  report, one retest of each finding the project lead declares
  remediated. Retest outcome is a supplementary report.

---

## 6. Vendor qualifications

- **Team.** Minimum two testers holding OSCP; at least one holding
  OSCP plus OSWE or OSEP. Named testers in the proposal; substitutions
  require written approval.
- **Insurance.** Professional indemnity cover of at least USD 1M.
  Certificate of insurance submitted with the proposal.
- **Experience.** At least two references from comparable
  fintech, SACCO, or multi-tenant SaaS engagements in East Africa
  within the last 3 years. References contactable during evaluation.
- **Data protection.** Data handling compliant with the Uganda
  Data Protection and Privacy Act, 2019 (DPA 2019). Signed NDA
  required before engagement kickoff. Where testers or data
  infrastructure are outside Uganda, DPA 2019 §19 safeguards apply.
- **Reporting language.** English.

---

## 7. Timeline (proposed)

| Stage | Duration |
|---|---|
| Proposal submission window | 2 weeks from brief issue |
| Vendor selection and notification | 1 week |
| NDA execution and kickoff | 1 week |
| Engagement | 5 business days |
| Report delivery | 5 business days after engagement |
| Remediation window | 30 days from report delivery |
| Retest | 5 business days |

Timeline is indicative; vendors may propose alternatives with
justification.

---

## 8. Evaluation criteria

| Criterion | Weight |
|---|---|
| Methodology (approach to Tier 1 items, evidence of RLS-specific testing) | 40% |
| Team qualifications (certifications, named testers) | 25% |
| Relevant experience (East Africa fintech / SACCO / multi-tenant SaaS) | 20% |
| Cost | 15% |

Evaluation is by the project lead. Ties broken by methodology score.
Vendors not selected will be notified in writing with the reason.

---

## 9. Data handling and confidentiality

- **NDA.** Signed before kickoff. Retention for the duration of the
  engagement plus 12 months.
- **Jurisdiction.** All test artefacts and working data reside in
  Ugandan-jurisdiction systems or, where that is impracticable, under
  DPA 2019 §19 safeguards.
- **Access control.** Test account credentials are provisioned for the
  engagement and revoked on retest completion. Named-tester attribution
  required for every login.
- **Destruction attestation.** At engagement close (after retest
  window), the vendor attests in writing to destruction of all
  test artefacts and working data not in the final report and evidence
  pack.
- **No data exfiltration.** No member personal data is to leave the
  staging environment. Any incidental exposure is reported in the
  finding, not retained as artefact.

---

## 10. System overview for vendors

- **Application.** Python 3.13 / Flask, modular monolith
  (ADR-0001). Web (Jinja2 templates), API v1 (JWT), member portal
  (session auth), and staff-facing admin.
- **Data tier.** PostgreSQL 17 with row-level security (ADR-0002).
  Every tenant-scoped table has RLS; tenants are distinguished by
  `tenant_id` in the session GUC. Five ADRs govern tenancy:
  ADR-0002, 0012, 0017, 0018, plus the RLS-convention ADR-0053.
- **Async.** Celery on Redis; batch and event queues; task-context
  isolation is the T10 control (see §3).
- **Storage.** S3-compatible object store for member documents
  (per-tenant prefix, presigned URLs, 5-minute TTL).
- **Secrets.** AWS Secrets Manager (ADR-0056 context). Application
  secrets are environment-resident in staging.
- **Outbound.** All egress is recorded per ADR-0055 (egress_events
  table, per-call redaction, fail-open) with anomaly rules over the
  recorded data.
- **Audit.** Hash-chained audit log (ADR-0006 context); daily verify
  via the T13 control.
- **Container supply chain.** Images are SBOM-attested and signed
  (ADR-0056); the deployment verify gate checks the signature at
  deploy time. If your methodology includes supply-chain review,
  ADR-0056 §7.10 defines the operator verification procedure.

ADRs 0001 through 0057 in `docs/adr/` are readable; vendors may cite
them in the proposal.

---

## 11. Prior art

- **Pre-engagement verifications** in §3 are the current state of
  the four T-series controls closed in Phase 9.2a session 1.
- **`docs/34_compliance_checklist.md`** enumerates every control the
  platform claims is operational. As of R0 (2026-11-05), the pen-test
  row (row 16) is `pending — external` and will not close until this
  engagement completes and findings are remediated.
- **No prior external pen-test has been run.** The §7.0 baseline is
  the first internal verification pass; this engagement is the first
  external one.

---

## 12. Submission

Proposals should address §4 through §9 of this brief and cite the
Tier 1, Tier 2, and Tier 3 items in §2 by T-number.

**Submission contact:** _[project lead email — to be confirmed]_
**Deadline:** _[2 weeks from issue — to be confirmed]_
**Format:** PDF or Markdown; response to each section numbered.

Questions during the submission window may be sent to the contact
above; answers are circulated to all vendors who requested the
brief.

---

## 13. Revision log

| Rev | Date | Change | Author |
|---|---|---|---|
| R0 | 2026-11-05 | Initial draft. Scope reproduced from `13_threat_model.md` §7; procurement structure authored here. | Project lead |