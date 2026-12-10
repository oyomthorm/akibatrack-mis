# Vision and Scope

Why SACCO MIS exists, who it serves, what it does, and — just as
importantly — what it does not do.

---

## 1. Vision

**Every SACCO and savings group in Uganda should have access to
professional-grade financial management software, whether it has 12
members or 12,000.**

Today, most SACCOs run on paper ledgers, Excel spreadsheets, or
older, siloed accounting software. Small groups run on a notebook and
a cash box. The result is:

- Members can't easily see their own balances.
- Managers can't produce timely reports for the board or the
  regulator.
- Fraud is hard to detect and even harder to prove.
- Growth is capped by the tools, not by demand.

SACCO MIS changes that: one platform, two editions, usable on a
cheap Android phone in a village and on an office desktop in Kampala.

---

## 2. Mission

Provide a **secure, multi-tenant, mobile-friendly platform** that lets
SACCOs and savings groups run their operations end-to-end:

- Register and manage members.
- Accept deposits and track savings.
- Track shares and pay dividends.
- Make, monitor, and collect loans.
- Run meetings (for groups) or branches (for SACCOs).
- Produce regulatory reports.
- Integrate with Uganda's mobile money and SMS rails.

All of this with **regulatory-grade accounting** and **internet-grade
security** at a price point that works for a 30-member village group.

---

## 3. Problem statement

### 3.1 For SACCOs (100–5,000 members)

| Problem | Impact |
|---|---|
| Manual ledgers, spreadsheets | Errors, fraud, slow reporting |
| No KYC trail | Cannot comply with UMRA; AML risk |
| No loan lifecycle | Ad hoc policies, poor recovery, high PAR |
| No IFRS 9 provisioning | Books don't reconcile with regulation |
| Reports take weeks | Board and UMRA deadlines missed |
| Members queue for balances | Poor experience, high staff load |
| No MoMo integration | Cash handling risk |

### 3.2 For informal savings groups (10–50 members)

| Problem | Impact |
|---|---|
| Cash box + notebook | Frauds, lost records, disputes |
| Meetings run on paper | Fines, attendance, share-out all manual |
| No visibility for members | Distrust, churn |
| No continuity between cycles | Group resets every 12 months |
| No record for donors | Unable to attract NGO support |

### 3.3 Common to both

- No affordable, Uganda-specific software.
- Existing tools are expensive or require a desktop PC and a
  reliable internet connection.
- English-only UIs, and interfaces designed for accountants, not
  tellers or group secretaries.

---

## 4. Product

### 4.1 One platform, two editions

SACCO MIS is a multi-tenant SaaS platform. Each customer is a
**tenant** with one of three editions:

| Edition | Target | Primary workflows |
|---|---|---|
| **SACCO** | UMRA-regulated cooperatives | Formal accounting, KYC, IFRS 9, regulatory returns |
| **Group** | VSLA / SILC / ROSCA / table banking | Cycle, meetings, fines, share-out |
| **Hybrid** | SACCOs running group-style products alongside formal ones | Both feature sets |

The edition is chosen at signup and can be changed later by a
platform admin. It drives the UI, the default products, and which
modules are enabled.

### 4.2 Capabilities (target state)

**Membership**

- Registration with KYC (NIN, photo, next of kin, beneficiaries).
- Document uploads.
- Search and statements.
- Membership cards.

**Savings**

- Multiple savings products.
- Deposits, withdrawals, interest accrual.
- Passbook view.
- Standing orders.

**Shares and dividends**

- Share purchases, transfers, redemptions.
- Dividend declaration and distribution.
- Share certificates.

**Loans**

- Full lifecycle: apply → appraise → approve → disburse → repay →
  close.
- Amortization (declining, flat, amortized).
- Guarantors and collateral.
- Penalties, arrears aging, restructuring.
- IFRS 9 provisioning.

**Accounting**

- Double-entry GL with per-tenant chart of accounts.
- Journal entries (auto + manual).
- Financial statements: TB, P&L, balance sheet, cash flow.
- Bank reconciliation.
- Fixed asset register.

**Group Edition**

- Cycles and meetings.
- Attendance and fines.
- Social and welfare funds.
- Share-out.

**Operations**

- Payments: MTN MoMo, Airtel Money.
- SMS notifications with per-tenant sender.
- Member self-service via web, USSD, and (later) mobile app.
- Reports including UMRA returns.

**Platform**

- Tenant self-signup and onboarding.
- Plans and billing.
- Feature flags.
- Support tooling (impersonation, tickets).
- Multi-tenant isolation with Postgres RLS.

**Platform operator console (Phase 1 Part 4)**

- Tenant lifecycle: view, suspend, exit, change plan.
- Platform staff account management.
- Consent-based impersonation with full audit trail.
- Platform-wide metrics (tenants, active subscriptions, MRR).

### 4.3 Editions and modules

| Module | SACCO | Group | Hybrid |
|---|---|---|---|
| Identity, dashboard | ✅ | ✅ | ✅ |
| Members + KYC | ✅ | ✅ | ✅ |
| Savings | ✅ | ✅ | ✅ |
| Shares | ✅ | — | ✅ |
| Loans (formal) | ✅ | — | ✅ |
| Group loans | — | ✅ | ✅ |
| Cycles, meetings, fines | — | ✅ | ✅ |
| Social/welfare funds | — | ✅ | ✅ |
| Share-out | — | ✅ | ✅ |
| Full accounting | ✅ | — | ✅ |
| Regulatory returns | ✅ | — | ✅ |
| MoMo, SMS | ✅ | ✅ | ✅ |
| **Platform operator console** | (operator only — not a tenant feature) | | |

---

## 5. Target market

### 5.1 Segments

| Segment | Size (Uganda) | ARPU potential | Priority |
|---|---|---|---|
| Tier-4 SACCOs | ~2,500 registered | High | P1 |
| Registered savings groups | ~10,000 | Medium | P2 |
| Unregistered groups | ~50,000+ | Low | P3 (freemium) |
| SACCO unions / umbrella bodies | ~30 | Very high | Phase 11+ |
| Regional (KE, TZ, RW) | large | High | v2 |

### 5.2 Geographic focus

**Year 1**: Uganda. Primary market: Central, Western, and Eastern
regions with the highest concentration of registered SACCOs.

**Year 2+**: Kenya, Tanzania, Rwanda — countries with similar
cooperative frameworks and mobile money ecosystems.

### 5.3 Customer profiles

See `docs/02_personas_journeys.md` for detailed personas.

High-level:

- **SACCO manager / CEO** — the buyer.
- **Teller** — daily operator, tech-skeptical, busy.
- **Loan officer** — mobile, needs offline-tolerant UX.
- **Accountant** — accuracy-focused, uses reports.
- **Board / auditor** — occasional user, read-only.
- **Group secretary** — operates the app during meetings, often on
  a shared phone.
- **Group treasurer** — holds the cash box, reconciles.
- **Member** — mostly self-service, uses USSD or SMS.
- **Platform admin** — SaaS operator, manages tenants, plans,
  platform staff, and support cases.

---

## 6. Business model

### 6.1 Pricing tiers (Phase 11)

| Plan | Target | Monthly UGX | Included |
|---|---|---|---|
| Free | Groups < 50 members | 0 | Core Group Edition, USSD |
| Standard | SACCOs 51–500 | 150,000 | Core + SMS quota |
| Premium | SACCOs 501–2,000 | 400,000 | + Custom domain, API, higher SMS quota |
| Enterprise | Multi-branch / unions | negotiated | + Dedicated DB, SLA, on-prem option |

Pricing is set in Phase 11 with real cost data. Target: 60% gross
margin.

### 6.2 Revenue streams

1. Subscriptions (primary).
2. SMS markup (small margin over provider cost).
3. MoMo transaction fees (pass-through + small markup).
4. Professional services (data migration, training) for Enterprise.

### 6.3 Cost structure

- Infrastructure (Postgres, K8s, Redis, S3): ~40%.
- SMS and MoMo (variable): ~30%.
- Support and operations: ~20%.
- Payment processing: ~5%.
- Other: ~5%.

---

## 7. Scope

### 7.1 In scope — Phase 0 to GA

The full list is in `docs/21_development_phases.md`. Summary:

- Multi-tenant platform with RLS-enforced isolation.
- SACCO Edition (members, savings, shares, loans, accounting,
  reports).
- Group Edition (cycles, meetings, fines, share-out).

- **Platform operator console** (tenant lifecycle, staff, impersonation).
- Payments via MTN MoMo and Airtel.
- SMS notifications.
- Member portal + USSD.
- REST API.
- Regulatory returns (UMRA, Ministry of Trade).
- Data protection compliance (DPA 2019).

### Future editions

A third edition — **Lender Edition** — is under consideration for
a future release. It would serve small money lenders and low-scale
microfinance institutions. The platform's core (multi-tenancy,
identity, audit, documents, GL) is already edition-agnostic; the
incremental work is vocabulary, a lender chart of accounts, and
loan products with multiple fee slots. See
`docs/27_lender_edition_note.md` for the analysis and the
decisions Phase 4 must make to keep the option open.

### 7.2 Out of scope — explicitly

Things we will **not** do, at least through GA:

| Out of scope | Why |
|---|---|
| Core banking features (current accounts, cheques) | Not our segment |
| Card issuance | Regulated, expensive, not needed |
| ATM networks | Different business |
| Investment products | Regulated, out of scope |
| Full HR / payroll | Adjacent, not core |
| Point of sale | Different product |
| Insurance products (as insurer) | Brokerage tracked in Phase v1.5 only |
| Cryptocurrency / blockchain | No market need in the segment |
| Loans to individuals (consumer lending) | We serve SACCOs, not lenders |
| Mobile wallets for members | MoMo is the wallet |
| **Impersonation without tenant consent** | Never — see ADR-0017 §D5 |
| **Platform admin editing tenant-scoped data mid-impersonation** | Explicitly blocked by `require_no_impersonation()` on privileged routes |
| **Cross-tenant analytics accessible to tenants** | Platform-only; tenants see only their own data |

### 7.3 Deferred — planned but not at MVP

| Deferred to | Feature |
|---|---|
| v1.1 | Airtel disbursements, USSD self-service, PWA offline, bank rec UI |
| v1.2 | NIRA NIN verification, bulk SMS, native mobile app |
| v1.5 | Umbrella/union hierarchy, insurance module, donor tracking, AGM pack, elections |
| v2 | Credit scoring, multi-currency, ClickHouse reporting, KE/TZ/RW expansion |

---

## 8. Success metrics

### 8.1 Product metrics

| Metric | Target (12 months post-GA) |
|---|---|
| Active tenants | 100 |
| Active members on platform | 100,000 |
| Weekly active staff users | 500 |
| Monthly transactions processed | 1,000,000 |
| MoMo transactions/month | 200,000 |
| Report exports/month | 5,000 |

### 8.2 Business metrics

| Metric | Target |
|---|---|
| MRR at 12 months | $30,000 |
| Gross margin | > 60% |
| CAC payback | < 9 months |
| Net revenue retention | > 100% |
| Churn (paid tenants) | < 5% annual |

### 8.3 Quality metrics

| Metric | Target |
|---|---|
| Availability | 99.9% |
| p95 UI latency | < 400 ms |
| Support first response | < 4 business hours |
| NPS | > 40 |
| Security incidents (customer data) | 0 |

### 8.4 Regulatory metrics

| Metric | Target |
|---|---|
| UMRA return on-time delivery | 100% |
| Breach notifications within 72h | 100% |
| DSRs resolved within 30 days | 100% |

---

## 9. Competitive landscape (brief)

| Competitor | Type | Strengths | Weaknesses we exploit |
|---|---|---|---|
| Excel / paper | Manual | Free, familiar | No reports, no audit, no integration |
| Generic accounting (QuickBooks) | Int'l SaaS | Feature-rich | Not SACCO-aware, no UMRA returns |
| Local SACCO software (desktop) | On-prem | Localized | Old UI, desktop-bound, no MoMo, expensive |
| Peer SaaS in East Africa | Regional | SACCO-aware | English-only, poor UX, weak on groups |
| MFI platforms (e.g. Musoni) | Enterprise | Rich features | Priced for MFIs, not SACCOs; no group edition |

**Our differentiation:**

1. **Two editions, one platform.** SACCO + Group.
2. **Mobile-first** for a market that is mobile-first.
3. **Uganda-specific**: UMRA returns, DPA 2019, MTN MoMo + Airtel,
   Luganda.
4. **Affordable**: freemium for small groups; per-tenant pricing
   undercuts on-prem alternatives.
5. **Security that regulators respect**: RLS, hash-chained audit,
   field-level encryption.
6. **Supportable by phone**: consent-based impersonation gives
   platform staff the ability to help a tenant without asking them to
   share credentials.

---

## 10. Guiding principles

These shape every product decision:

1. **Regulatory fit first.** UMRA, DPA 2019, IFRS 9 are not features;
   they are the baseline.
2. **Mobile-first, bandwidth-frugal.** Every screen must work on 2G
   and on a cheap Android.
3. **Security by construction.** Isolation, encryption, and audit
   are architectural, not bolt-on.
4. **Data belongs to the tenant.** Full export on demand. No lock-in.
5. **Boring technology.** Postgres, Flask, Celery — no exotic
   dependencies for a financial system.
6. **One codebase, two editions.** Config-driven, not fork-driven.
7. **Small team, sharp tools.** No microservices at MVP.
8. **Local languages matter.** Luganda at MVP; Runyankole, Acholi,
   Swahili later.
9. **No surprises.** Published status page, changelog, and pricing.
10. **Regulated SaaS is a trust business.** Every incident is
    handled transparently.
11. **Consent is not optional.** No support action touches tenant
    data without the tenant's explicit, recorded permission. See
    ADR-0017 §D5.

---

## 11. Stakeholders

| Stakeholder | Interest |
|---|---|
| SACCO board | Governance, reporting accuracy |
| SACCO management | Operational efficiency, member satisfaction |
| SACCO staff | Daily usability |
| SACCO members | Visibility, reliability |
| Group members | Trust, accessibility, low cost |
| UMRA | Regulatory returns, soundness |
| PDPO / DPA | Data protection compliance |
| FIA | AML/CFT |
| MTN MoMo, Airtel | Payment integrations |
| Africa's Talking | SMS / USSD |
| NIRA | NIN verification (Phase 8) |
| NGOs / donors | Group records for program reporting |
| Investors | Growth, margins, defensibility |
| Employees | Building something meaningful |

---

## 12. Constraints

### 12.1 Technical

- Must run on a single region initially (Uganda).
- Must operate on intermittent connectivity for field staff.
- Must support 2G bandwidth.
- Must integrate with mobile money APIs that vary in reliability.

### 12.2 Legal

- Uganda data residency preferred.
- DPA 2019 compliance mandatory.
- UMRA reporting mandatory for SACCO edition.
- FIA/AML obligations.
- Terms of Service and DPA per tenant.

### 12.3 Commercial

- Price sensitivity in the segment.
- Cash-strapped SACCOs; annual prepay may be needed.
- Support cost must scale sub-linearly with tenants.

### 12.4 Organisational

- Small team.
- 16-week MVP window.
- Must ship working product before running out of runway.

---

## 13. Assumptions and risks

**Assumptions**

- Uganda's mobile money penetration continues to grow.
- UMRA continues to encourage digitization.
- SACCOs will pay a monthly SaaS fee if it saves staff time and
  avoids regulator findings.
- Group leaders will adopt a phone-based workflow if simple enough.

**Top risks**

- Slow adoption in a market used to free/paper tools.
- Regulatory change mid-build.
- Provider (MoMo, SMS) reliability.
- Payment fraud (external, not ours).
- Key-person dependency on a small team.

Mitigations are in `docs/19_implementation_document.md` §16 and the
risk register.

---

## 14. What success looks like

Three years in:

- 500+ tenants on the platform.
- 500,000+ members managed through it.
- Zero confirmed customer-data breaches.
- Regulatory returns on time for every SACCO edition tenant.
- Support tickets per tenant trending down while new tenants
  onboard faster.
- A second country launched.
- A team that ships every phase on schedule because the foundation
  was right.

---

## 15. References

- `docs/02_personas_journeys.md` — who uses it and how
- `docs/03_domain_glossary.md` — vocabulary
- `docs/19_implementation_document.md` — full design
- `docs/21_development_phases.md` — delivery plan
- `docs/adr/0017-platform-admin-role-split.md`
- `docs/adr/0018-platform-admin-rls-context.md`
- ADR-0001 — Modular monolith
- ADR-0009 — Jinja + HTMX over SPA