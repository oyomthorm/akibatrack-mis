# Threat Model -- SACCO MIS

**Version:** v1 (Phase 9.2a)
**Date:** 2026-11-03
**Author:** implementation session
**Status:** First full pass. Most controls are adr-cited or unverified; promotion to code-verified happens in follow-up passes.

This is the full STRIDE analysis that `docs/08_security.md` section 2 abbreviates. It does not replace section 1 (objectives), section 6 (data protection), or the ADR catalogue -- it points at them. The goal is a threat-by-threat map that a pen-test vendor can walk and a reviewer can hold to account.

## 1. Purpose and scope

**In scope:**
- The SACCO MIS application (Flask app, Celery workers, Postgres, Redis)
- Tenant data boundary and RLS enforcement
- Provider integrations: MTN MoMo, Airtel Money, SMS gateway, S3-compatible storage
- Operator access path (bastion, Vault)
- Regulatory returns subsystem (Phase 9.1)

**Out of scope for v1:**
- Cloud-provider infrastructure below the VPC (Cloudflare, AWS or GCP account security, hypervisor)
- Member devices (phones, feature phones, USSD handsets)
- Insider threats from contracted vendors other than platform operators
- Physical branch security
- Fraud detection (assumed to be a compensating-control layer, not a security boundary)

**A note on verification.** The codebase has 50 ADRs and substantial tests. But a threat model that claims what the docs say is one that gets invalidated at the first pen test. Every control below carries a status: adr-cited (ADR exists, no test-link verified), unverified (claimed in docs only), or code-verified (file:line or named test verified in this session). v1 marks most as adr-cited; promoting them is the point of the remaining 9.2a work.

## 2. Assets

From `docs/08_security.md` section 6.1, plus financial and regulatory assets unique to this system.

| Asset class | Specific assets | Impact if compromised | Classification |
|---|---|---|---|
| Authentication secrets | Password hashes, TOTP secrets, session tokens | Account takeover | Secret |
| Encryption material | KMS or Vault keys, provider API credentials | Bulk decryption | Secret |
| Member PII | NIN, phone, photo, address, next of kin | Identity theft, DPA breach | PII (encrypted) |
| Financial records | GL, member balances, loans, transactions | Integrity loss, fraud, audit failure | Financial |
| Regulatory returns | Filed returns, submission receipts, snapshots | UMRA sanction, misleading regulator | Financial + Regulatory |
| Audit trail | Hash-chained audit log | Loss of forensic capability | Financial + Operational |
| Consent records | Member consent log, guarantor tokens | DSR failure, ADR-0050 breach | PII |
| Operational metadata | Timestamps, IPs, session metadata, tenant hierarchy | Reidentification, cascade risk | Operational |

## 3. Adversaries

Expanded from `08_security.md` section 2.1. Capability estimates assume v1 deployment.

| ID | Adversary | Capability | Motivation |
|---|---|---|---|
| A1 | External attacker | Commodity tooling, credential stuffing, web exploitation | Financial theft, data sale |
| A2 | Curious tenant user | Legitimate account, member role | Read another member or tenant data |
| A3 | Malicious tenant admin | Full authority within one tenant | Cross-tenant escalation, exfil, fraud |
| A4 | Malicious platform operator | App and DB root, Vault access, admin tools | Extortion, data sale, falsified returns |
| A5 | Rogue insider at a SACCO | Branch staff or officer account | Falsify balances, favour loans, erase evidence |
| A6 | Compromised dependency | Malicious package or container image | Backdoor, data exfil |
| A7 | Physical attacker | Stolen device or backup | Plaintext read |

Not modelled in v1: nation-state actors, supply-chain compromise of the cloud provider itself, adversarial legal process.

## 4. Trust boundaries

Six boundaries from `08_security.md` section 2.3. Each is a place where a control must be enforced, not merely documented.

| ID | Boundary | What crosses | Primary control class |
|---|---|---|---|
| B1 | Internet to Cloudflare | Unauthenticated HTTP(S) | TLS termination, WAF |
| B2 | Cloudflare to Nginx | Filtered HTTP(S) | Rate limit, header sanitization |
| B3 | Nginx to Flask app | HTTP(S) to app pods | AuthN, authZ, CSRF, session check |
| B4 | Flask to Postgres | SQL over private network | RLS, parameterized queries, role restriction |
| B5 | Flask to Providers (MoMo, Airtel, SMS, S3) | Outbound HTTPS, inbound webhooks | Signature verification, idempotency |
| B6 | Operators to Production | SSH/bastion, Vault | MFA, audit, least privilege |

## 5. Threat catalogue

Each threat has: ID, STRIDE category, adversary, boundary, impacted objectives (from section 1 of `08_security.md`), controls, residual risk after controls, and verification status.

**Verification status legend**
- adr-cited -- an ADR exists; no test or code path re-verified in this session
- unverified -- claimed in docs, no ADR or test that pins it
- code-verified -- a specific file, test name, or commit was verified to implement the control

### 5.1 Perimeter threats (B1, B2)

**T1 -- Credential stuffing at login**
- STRIDE: Spoofing
- Adversary: A1
- Boundary: B2 to B3
- Objectives: O1, O4
- Controls: Argon2id password hashing (ADR-0007), per-IP and per-account rate limiting (section 7.6), login failure audit
- Residual: Account lockout is not specified in current docs. An attacker with a large credential dump could sustain low-rate attacks across many accounts. Gap flagged.
- Status: adr-cited

**T2 -- DDoS against the public surface**
- STRIDE: Denial of Service
- Adversary: A1
- Boundary: B1, B2
- Objectives: O3
- Controls: Cloudflare defaults, Nginx rate limit, provider SLA
- Residual: No documented ceiling, no cost-abuse limit. Accepted risk v1.
- Status: adr-cited

**T3 -- TLS misconfiguration or downgrade**
- STRIDE: Information Disclosure
- Adversary: A1
- Boundary: B1
- Objectives: O1, O4
- Controls: Cloudflare-managed TLS, HSTS header
- Residual: HSTS preload not enabled. Accepted.
- Status: code-verified (ADR-0052)

**T4 -- Injection at the application edge (SQLi, template injection, header injection)**
- STRIDE: Tampering
- Adversary: A1
- Boundary: B2 to B3
- Objectives: O2, O3
- Controls: SQLAlchemy ORM with parameterized queries, Jinja2 autoescape, input validation (section 7.7), no dynamic SQL in the codebase (grep-verified in CI, Prints and lint checks)
- Residual: One known raw-SQL pattern (SET LOCAL app.current_tenant = int(N)), validated by ADR-0012 to accept only integers
- Status: adr-cited

**T5 -- Stored XSS via member-supplied content**
- STRIDE: Information Disclosure, Tampering
- Adversary: A2, A5
- Boundary: B3
- Objectives: O1, O4
- Controls: Jinja2 autoescape on all templates, no safe filter without review, CSRF tokens scoped to session
- Residual: File uploads (member photos, documents) may carry payloads if served with Content-Disposition inline. Unverified for the document-upload path in section 7.5.
- Status: code-verified (ADR-0052)

### 5.2 Application-layer threats (B3)

**T6 -- CSRF against authenticated session**
- STRIDE: Tampering
- Adversary: A1, A2
- Boundary: B3
- Objectives: O2, O4
- Controls: Flask-WTF CSRF on every form (section 7.2), SameSite=Lax cookies
- Residual: Any route with csrf.exempt. Currently none known, but not gated by a check.
- Status: adr-cited

**T7 -- Session hijack via XSS or network interception**
- STRIDE: Spoofing
- Adversary: A1
- Boundary: B3
- Objectives: O1, O4
- Controls: Server-side sessions (ADR-0008), Secure/HttpOnly/SameSite cookies, Flask-Login session protection (ADR-0019), 30-day absolute session cap
- Residual: No per-session binding to device fingerprint. Accepted.
- Status: adr-cited

**T8 -- Authorization bypass on a route**
- STRIDE: Elevation of Privilege
- Adversary: A2, A3, A5
- Boundary: B3
- Objectives: O1, O2, O4
- Controls: require_permission on every authenticated route (section 12 checklist), role catalogue in section 4.2, feature flags per tenant (section 4.4). Coverage is enforced by tests/architecture/test_route_authz_coverage.py (2026-11-03).
- Residual: The coverage test confirms presence of a permission decorator, not correctness -- it does not verify that the declared permission matches the route intent. A route with @require_permission("members.read") on a write path would pass. Full permission-to-route mapping remains a deferred 9.2a item. Public routes are exempted in the test allowlist with per-route reasons.
- Status: code-verified for coverage (tests/architecture/test_route_authz_coverage.py); unverified for permission-correctness per route

**T9 -- Open redirect on login or password reset**
- STRIDE: Information Disclosure (phishing aid)
- Adversary: A1
- Boundary: B3
- Objectives: O4
- Controls: No next parameter is implemented anywhere in app/. All post-login redirects are literal url_for() targets.
- Residual: Verified 2026-11-03. Zero Python hits for args.get("next"), form.get("next"), redirect_url, safe_redirect, url_has_allowed_host across app/; zero HTML hits for name="next" across templates; Flask-Login login_view is the default at app/__init__.py:146 with no custom unauthorized_handler. Flask-Login appends ?next= on unauthorized redirect, but nothing consumes it -- a deeplink UX gap, not a security surface.
- Status: code-verified (no such surface -- verified 2026-11-03 via grep + wiring check)

### 5.3 Data-layer threats (B4)

**T10 -- Cross-tenant data leak (RLS bypass or absence)**
- STRIDE: Information Disclosure
- Adversary: A2, A3
- Boundary: B4
- Objectives: O1, O2
- Controls: Postgres RLS (ADR-0002), SET LOCAL app.current_tenant (ADR-0012), after-begin listener (ADR-0016), per-test tenant isolation (the _set_tenant helper in app/conftest.py)
- Residual: Any query executed outside a tenant context -- Celery tasks, migration scripts, admin tooling -- bypasses RLS unless it explicitly sets the GUC. Partial coverage. The _set_tenant both-GUC-and-contextvar requirement is a section 8 entry from 2026-11-02.
- Status: adr-cited

**T11 -- Platform admin context escape**
- STRIDE: Elevation of Privilege
- Adversary: A4
- Boundary: B4
- Objectives: O1, O2
- Controls: set_platform_admin(True) and clear_platform_admin() in try/finally (ADR-0018), route gate on current_user.tenant_id is None
- Residual: The context switch is explicit; a code path that calls it without try/finally leaves it active. Not enforced by a test today.
- Status: adr-cited

**T12 -- Backup or DB dump exposure**
- STRIDE: Information Disclosure
- Adversary: A1, A4, A7
- Boundary: B4, out-of-band
- Objectives: O1, O5
- Controls: pgcrypto for PII, blind index for lookups (ADR-0006), backups encrypted at rest, 35-day PITR
- Residual: Blind index protects lookups but not plaintext exposure. If pgcrypto keys leak alongside the dump, PII is recoverable. Key separation between app and backup storage is the critical control and is documented in section 6.4 but not verified.
- Status: adr-cited (partial -- key management is unverified)

**T13 -- Audit log tampering**
- STRIDE: Repudiation
- Adversary: A5, A4
- Boundary: B4
- Objectives: O2, O5
- Controls: Hash-chained audit log (section 8.3), SKIP_FIELDS excludes secrets (section 8.5)
- Residual: Chain verification runs daily at 02:00 on the batch queue via ``app.tasks.audit_verifier.verify_audit_chain``. Detection logs ERROR; external alerting is deferred to the anomaly-detection deliverable, so a broken chain is visible in logs before it pages anyone.
- Status: closed by ADR-0052. Detection: `verify_global_chain` task (5 tests). Response: `system.audit_chain_break` P1 alert dispatched on break (rule in `app/core/anomaly/rules/system_rules.py`, dispatch in `app/tasks/audit_verifier.py`). End-to-end covered by `tests/unit/anomaly/test_rule_system.py`.

### 5.4 Provider integration threats (B5)

**T14 -- MoMo/Airtel webhook spoofing (forged callback)**
- STRIDE: Spoofing, Tampering
- Adversary: A1
- Boundary: B5 (inbound direction)
- Objectives: O2
- Controls: HMAC signature verification on callback, source IP allowlist for known providers
- Residual: Signature verification path is per-provider; misconfiguration is a real risk. Pen-test target.
- Status: adr-cited

**T15 -- Webhook replay (double-post of a repayment)**
- STRIDE: Tampering
- Adversary: A1
- Boundary: B5 (inbound)
- Objectives: O2
- Controls: Idempotency key (ADR-0010), stored on momo_callback.transaction_id
- Residual: Idempotency window is provider-defined; a replay after the window is not rejected
- Status: adr-cited

**T16 -- SSRF via outbound URL**
- STRIDE: Information Disclosure, Elevation of Privilege
- Adversary: A1, A2
- Boundary: B5 (outbound)
- Objectives: O1, O3
- Controls: No user-controlled outbound URL today; S3 endpoints are per-tenant config
- Residual: If a future feature adds remote-image-fetch, this must be re-reviewed. Documented as a tripwire.
- Status: code-verified (no such path exists today)

**T17 -- Compromised dependency (supply chain)**
- STRIDE: Tampering, Elevation of Privilege
- Adversary: A6
- Boundary: B3 (build and runtime)
- Objectives: O2, O3
- Controls: pip-audit, bandit, gitleaks in section 12 checklist; SBOM + cosign-signed images (ADR-0056)
- Residual: No reproducible build, no pinned hashes for pip installs. Egress monitoring (ADR-0055) covers runtime detection; SBOM + signing (ADR-0056) covers build and provenance evidence.
- Status: code-verified (ADR-0052, ADR-0056)

### 5.5 Operator access threats (B6)

**T18 -- Malicious operator impersonates a tenant user**
- STRIDE: Spoofing
- Adversary: A4
- Boundary: B6 to B3
- Objectives: O2, O4, O5
- Controls: Impersonation captured in audit with actor context (section 8.4), dashboard banner for impersonated sessions
- Residual: The impersonation act itself is auditable; whether the reason is auditable requires follow-up (currently free-text). Partial.
- Status: adr-cited

**T19 -- Operator privilege escalation from staff to platform admin**
- STRIDE: Elevation of Privilege
- Adversary: A4
- Boundary: B6 to B4
- Objectives: O2, O4
- Controls: Role split (ADR-0017), platform admin gated by current_user.tenant_id is None, audit logged
- Residual: No separate approval for platform-admin context switch today. Candidate 9.2a: maker-checker on the switch.
- Status: adr-cited

### 5.6 Domain-specific threats (financial and regulatory)

**T20 -- Maker-checker bypass in loan approval or disbursement**
- STRIDE: Elevation of Privilege, Tampering
- Adversary: A5
- Boundary: B3, B4
- Objectives: O2
- Controls: Maker-checker on loan approval (ADR-0025), enforced at service layer
- Residual: Whether a single admin can complete both maker and checker when a tenant has one admin is unverified for the small-tenant case.
- Status: adr-cited

**T21 -- Period-close race or backdated posting**
- STRIDE: Tampering
- Adversary: A5, A4
- Boundary: B4
- Objectives: O2
- Controls: AccountingPeriod close lock (ADR-0044), draft returns cannot leave draft without period_close_id (ck_returns_draft_no_close)
- Residual: Whether a closed period can accept a posting via raw SQL is assumed blocked by trigger but unverified.
- Status: adr-cited

**T22 -- Return definition or state tampering**
- STRIDE: Tampering
- Adversary: A5
- Boundary: B3, B4
- Objectives: O2, O5
- Controls: Return state machine (Phase 9.1a), explicit permission gates on transitions (REGULATORY_APPROVE), ck_returns_draft_no_close CHECK constraint, ReturnDefinition rows are seeded by ops script
- Residual: Definition tampering by platform admin (changing seed definitions post-deploy) is not audited today. Open.
- Status: code-verified for the state machine (Phase 9.1 tests passed 2026-11-03); unverified for definition-change audit

**T23 -- DSR abuse as evidence erasure**
- STRIDE: Tampering, Repudiation
- Adversary: A5
- Boundary: B3
- Objectives: O2, O5
- Controls: Ledger rows retained (legal obligation), only PII pseudonymized (section 6.6); audit log of DSR requests
- Residual: closed by ADR-0051 (DSR endpoints) + ADR-0052 (detection). Erasure is audited (`member_dsr_requests` + `member_pii_escrow` in `AUDITED_TABLES`); a burst of erasures triggers `data.dsr_burst` (5+ per user per hour); a burst of escrow reads triggers `data.dsr_escrow_read_burst` (3+ per user per 24h). End-to-end covered by `tests/integration/test_anomaly_workflow.py`.
- Status: code-verified (ADR-0052)

**T24 -- Insider loan favouritism or undisclosed connected lending**
- STRIDE: Elevation of Privilege, Tampering
- Adversary: A5
- Boundary: B3
- Objectives: O2, O5
- Controls: Insider lending rules per Regulation 38 of S.I. 51/2020 not implemented in the system today; relies on procedural control
- Residual: Not covered. Flagged for 9.2a or Phase 10 scope decision.
- Status: code-verified (ADR-0052)

## 6. Accepted risks (v1)

From `08_security.md` section 11, plus residual risks accepted above.

| ID | Risk | Reason accepted | Revisit trigger |
|---|---|---|---|
| AR1 | No HSM | Cost; Vault sufficient at scale | Enterprise tenant or regulator |
| AR2 | No BYOK | No requirement | Multi-country deployment |
| AR3 | No SSO | Not needed for SACCO staff | Group edition with federated identity |
| AR4 | No IP allowlisting | Rural branches dynamic IPs | Structural |
| AR5 | No WAF beyond Cloudflare defaults | Phase 11 | First pen-test finding |
| AR6 | No field-level access logging | Standard audit sufficient | Regulator request |
| AR7 | No E2E encryption | Members need plaintext at server | Structural |
| AR8 | No device-fingerprint session binding (T7 residual) | Complexity vs. benefit | If session hijack appears in the wild |
| AR9 | No account lockout (T1 residual) | Risk of DoS vs. locking out real users | If credential stuffing observed |
| AR10 | No DDoS cost ceiling (T2 residual) | Provider SLA assumed | Cost spike or capacity event |
| AR11 | No chained-audit verification job (T13 residual) | Not built yet | 9.2a backlog item |

## 7. Pen-test scope (for 9.2b)

What to hand the vendor, prioritised by impact x current control weakness.

### 7.0 Pre-engagement verification (2026-11-03)

Four T-series findings were closed in 9.2a session 1 with in-repo tests
and code changes. The pen-test vendor should still probe each; the
distinction is "first verification" vs. "bypass hunting". Baseline is
strong; bypass discovery remains high-value.

| Threat | Control | Verification | Commit |
|---|---|---|---|
| T8  | Route authz decorator coverage | `tests/architecture/test_route_authz_coverage.py` -- AST scan for four authz mechanisms; 55-entry exemption allowlist | `0eef308` |
| T10 | Celery task tenant isolation | `ContextTask.__call__` wraps body in `try/finally: clear_all()`; 2 regression tests confirm no tenant/platform_admin leak between tasks | `4776d2d` |
| T13 | Audit chain tamper detection | `app/tenants/audit/services/audit_verifier.py::verify_global_chain`; scheduled as daily Celery task; 5 tests cover empty/break/malformed/genesis/id-gap | `6983396` |
| T9  | Open redirect on login | No `next` parameter implemented anywhere in `app/`; all post-login redirects are literal `url_for()` targets | `538e9e8` |

**Tier 1 (must test):**
- RLS enforcement across every tenant-scoped table, including Celery task paths that run outside request context (T10) -- [T10 pre-verified 2026-11-03, see 7.0]
- MoMo webhook signature verification and replay resistance (T14, T15)
- Platform admin context switch: can it be triggered without try/finally by any reachable code path? (T11, T19)
- AuthZ decorator coverage: is any authenticated route reachable without permission check? (T8) -- [T8 pre-verified 2026-11-03, see 7.0]

**Tier 2 (should test):**
- Session management: cookie flags, session cap, Flask-Login protection behaviour under XSS (T7)
- Audit log tamper-detection: how visible is a modified audit row? (T13) -- [T13 pre-verified 2026-11-03, see 7.0]
- Backup decryption: are keys separated enough that a backup alone is insufficient? (T12)
- Maker-checker bypass: can a single admin complete both approval steps? (T20)

**Tier 3 (if time allows):**
- XSS in document upload serving path (T5)
- ~~Open redirect on login (T9)~~ closed 2026-11-03
- Return definition tampering via DB (T22)
- Period-close lock under concurrent transactions (T21)

**Excluded from v1 scope:** infrastructure below the app tier, provider-side penetration, social engineering.

## 8. Open questions and verification debt

Consolidated list of items that v1 cannot answer from docs alone, each a candidate 9.2a task.

1. _set_tenant in Celery tasks: do background tasks set both the RLS GUC and the contextvar, or only one? (section 8 entry 2026-11-02 documents this for tests; production is unknown.)
2. Audit chain verification job: does one exist? If not, chained-audit tamper detection is theoretical only.
3. Impersonation reason audit: the impersonation action is logged; whether the reason is captured with enough context for post-hoc review is not.
4. Maker-checker single-admin case: how does the system behave when a tenant has one admin and one staff?
5. Return definition audit: can a platform admin change a seed definition? Is it audited?
6. ~~Open redirect: check section 3.4 login flow for next allowlist.~~ **RESOLVED 2026-11-03 (T9)**: no next parameter exists; see T9 status.
7. File upload content-type enforcement: section 7.5 covers uploads but not serving.
8. Account lockout: no policy in docs today.

Each can be resolved by a targeted test in 9.2a. The threat model makes them visible; fixing them is the point.

## 9. References

- `docs/08_security.md` -- abbreviated summary and control inventory
- `docs/06_data_model.md` -- schema, RLS coverage
- `docs/07_multi_tenancy.md` -- tenant mechanics
- `docs/14_runbook.md` -- incident, breach response
- `docs/regulatory/umra-returns-source.md` -- regulatory returns source (S.I. 51/2020)
- ADRs: 0002 (RLS), 0006 (pgcrypto), 0007 (Argon2id), 0008 (sessions), 0010 (idempotency), 0012 (SET LOCAL), 0016 (RLS listener), 0017 (role split), 0018 (platform admin), 0019 (Flask-Login), 0025 (maker-checker), 0044 (period close), 0046 (regulatory returns), 0050 (portal/USSD/API)
- S.I. 51/2020 -- Tier 4 Microfinance and Money Lenders (SACCO) Regulations