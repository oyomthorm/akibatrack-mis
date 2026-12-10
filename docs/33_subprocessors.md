# Sub-Processor Register

**Status:** Published
**Publication status:** Draft R0 — legal review of DPA 2019 section
references required before external publication.
**Effective date:** 2026-11-05
**Last revised:** 2026-11-05 (R0 — initial publication)
**Owner:** Data Protection Officer (DPO)
**Review cadence:** On change; full review annually

---

## 1. Purpose and commitment

This register lists every third party that processes personal data on
behalf of the SACCO MIS platform, as required by the Uganda Data
Protection and Privacy Act, 2019 (DPA 2019) §16 (obligations of a data
processor) and §16(3) (notification of changes to sub-processors).

It exists so that:

- **Tenants** can audit who touches their members' data.
- **Prospective tenants** can review the register before signing.
- **The platform** has a single, authoritative record of its processor
  relationships — the register, not the codebase, is what we assert to
  regulators and customers.

**Commitment.** We will not add a new sub-processor that processes
personal data without first:

1. Updating this register (a new revision, R*n*+1).
2. Notifying all existing tenants at least **30 days** before the new
   processor begins processing, so a tenant may object.
3. Executing a written data processing agreement with the processor.

A processor removed from service is marked **Retired** in the revision
log and its row is retained for audit.

---

## 2. Current sub-processors

These parties process personal data on the platform's behalf **today**.

| # | Sub-processor | Purpose | Personal data categories | Jurisdiction | DPA / contract | Notes |
|---|---|---|---|---|---|---|
| 1 | **Africa's Talking** | SMS delivery — OTP codes, guarantee notifications, payment reminders, member alerts | Phone numbers; message bodies (which may contain OTP codes, names, amounts, guarantee URLs) | Kenya (Nairobi); Uganda operations | *To be confirmed — see §6* | Live. ADR-0049. Per-tenant credentials. API key stored in AWS Secrets Manager. Endpoint `api.africastalking.com`. |
| 2 | **Cloudflare, Inc.** | (a) Turnstile bot protection on signup and login; (b) CDN / WAF / TLS termination at the edge | (a) IP address, email address, Turnstile response token; (b) IP address, request metadata in transit | Global (US-headquartered) | Cloudflare standard DPA — *confirm current terms* | Turnstile optional in dev, required in prod (`TURNSTILE_SECRET_KEY`). WAF/TLS per `08_security.md` §3. Endpoint `challenges.cloudflare.com`. |
| 3 | **Amazon Web Services (AWS)** | (a) S3 — member documents, database backups; (b) Secrets Manager — application and provider secrets; (c) *planned:* SES — transactional email | (a) All tenant data at rest (encrypted); (b) secrets (not personal data per se, but access to it); (c) email addresses, token URLs | **af-south-1 (Cape Town, South Africa)** for S3 | AWS Customer Agreement / AWS DPA — *confirm Uganda DPA 2019 adequacy position* | Region set by `S3_REGION=af-south-1`. If `S3_ENDPOINT` points at self-hosted MinIO, that deployment is **not** an AWS sub-processor — document per-tenant. |
| 4 | **Email relay** — *dev:* Google (Gmail SMTP); *prod (planned):* AWS SES | Transactional email — password reset, email verification | Email addresses; reset/verification token URLs | Dev: Google (global). Prod: AWS (per above) | Google Workspace DPA (dev only); AWS (prod) | **Development uses Gmail only — no production personal data flows through it.** Production intent is SES, which folds into row 3. Until SES is live, production email must not be enabled. |

### 2.1 Processors scheduled but not yet live

Disclosed for transparency. These parties **do not process personal
data today**. They will be added to §2 when the integration goes live,
and tenants will be notified per §1.

| Sub-processor | Purpose | Expected | Personal data (when live) | Jurisdiction |
|---|---|---|---|---|
| **MTN MoMo** | Mobile-money collections (billing) | Phase 7 | Phone number, amount, transaction reference | Uganda |
| **Airtel Money** | Mobile-money collections | Phase 7 | Phone number, amount, transaction reference | Uganda |

Both are **stubs in the current codebase** (`mtn_momo_stub`; `mobile_money/base.py`). No outbound call is made.

### 2.2 Infrastructure providers that do not process personal data

Listed for completeness. These handle **no personal data** in the
course of their function and are therefore not sub-processors under
DPA 2019 §16. They are disclosed so tenants can see the full supply
chain.

| Provider | Role | Data handled |
|---|---|---|
| **GitHub Container Registry** | Hosts signed container images (ADR-0056) | Image layers only — no tenant or member data |
| **jsDelivr** | Public CDN serving static front-end assets (CSP allows `cdn.jsdelivr.net` for style/script/font) | No data stored. Client IP visible in transit, as with any CDN. |

### 2.3 Planned observability (not active)

`SENTRY_DSN` and `OTEL_EXPORTER_OTLP_ENDPOINT` are **empty** in the
current configuration. No error-reporting or telemetry data leaves the
platform today. When either is enabled, the vendor will be assessed and
added to §2 — Sentry in particular can receive personal data in error
payloads and will require a DPA and redaction review before activation.

---

## 3. What we do not do

- **No sale of personal data.** We do not sell, rent, or trade personal data to any third party.
- **No advertising or tracking processors.** No ad networks, analytics SDKs, or behavioural-tracking vendors are integrated.
- **No KYC / identity-verification bureau.** National Identification Numbers (NIN) are encrypted and stored internally (`nin_enc`, `nin_hash`; ADR-0006). They are **never** transmitted to an external verification vendor.
- **No cross-border transfer without safeguards.** Where a processor stores or processes data outside Uganda (see §4), transfer relies on the processor's contractual safeguards and the DPA 2019 cross-border provisions. Tenants are informed via this register.
- **No sub-processor may further sub-contract** without our written consent and an equivalent data-processing agreement.

---

## 4. Cross-border transfers

Uganda DPA 2019 §19 [verify] restricts transfer of personal data outside
Uganda absent adequate protection or appropriate safeguards. The current
position:

| Processor | Storage / processing location | Transfer basis |
|---|---|---|
| AWS (S3) | **South Africa** (`af-south-1`, Cape Town) | AWS DPA; African Union Malabo Convention alignment — *legal confirmation pending* |
| Cloudflare | **Global edge** (US-headquartered) | Cloudflare DPA; standard contractual clauses |
| Africa's Talking | **Kenya** (Nairobi) | AT DPA — *to be executed* |
| Google (dev only) | Global | Not used for production personal data |

**Action item (tracked in debt register):** legal confirmation of the
Uganda DPA 2019 §19 [verify] basis for each row above before the first
production tenant onboards.

---

## 5. Change process

1. **Proposal** — engineering identifies a need for a new processor.
2. **Assessment** — DPO reviews: data categories, jurisdiction, security posture, DPA availability, cross-border basis.
3. **Contract** — a written DPA is executed **before** any personal data is sent.
4. **Register update** — new row in §2, revision log entry, `Last revised` bumped.
5. **Tenant notification** — all existing tenants notified at least 30 days before processing begins; objection window opens.
6. **Go-live** — only after the objection window closes without unresolved objection.
7. **Retirement** — a processor no longer used is moved to "Retired" in the revision log; its row is retained.

Emergency changes (e.g. a processor breach requiring immediate
replacement) follow the same steps in compressed form, with
notification **before** the replacement begins processing where
practicable.

---

## 6. Contracts and open confirmations

| Processor | DPA status | Owner | Target |
|---|---|---|---|
| Africa's Talking | **Not yet executed** | DPO / legal | Before first production SMS in a live tenant |
| Cloudflare | Standard DPA — confirm current version | DPO | Before production |
| AWS | AWS DPA accepted via account terms — confirm Uganda basis | DPO | Before first production tenant |
| Email (SES) | AWS (folds into row above) | DPO | Before production email enabled |
| MTN MoMo | Not applicable — not live | DPO | Phase 7, before go-live |
| Airtel Money | Not applicable — not live | DPO | Phase 7, before go-live |

> **The register is honest about what is not yet done.** A processor row
> marked "not yet executed" means the relationship is live in code but
> the contract is pending. That is a compliance gap, disclosed rather
> than hidden.

---

## 7. Contact

Questions, audits, or objections regarding sub-processors:

**Data Protection Officer**
Email: *[DPO contact — to be confirmed]*
Address: *[registered address — to be confirmed]*

Tenant objections to a new sub-processor must be raised within the
30-day window in §1. Objections are reviewed by the DPO; where an
objection cannot be resolved, the tenant may terminate the affected
service without penalty.

---

## Revision log

| Rev | Date | Change | Author |
|---|---|---|---|
| R0 | 2026-11-05 | Initial publication. Live processors: Africa's Talking, Cloudflare, AWS, Email (dev only). Stubs disclosed: MTN MoMo, Airtel Money. No KYC vendor. | DPO |