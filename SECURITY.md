\# Security Policy



SACCO MIS handles financial data and personal information for SACCOs

and savings groups across Uganda. Security is a first-class requirement,

not a feature.



This document describes:



\- How to report a vulnerability.

\- What is in scope.

\- What we ask from researchers.

\- Our disclosure commitments.

\- The security controls already in place.



\---



\## 1. Reporting a vulnerability



\*\*Do not open a public GitHub issue for security problems.\*\*



\### Preferred channel



Email \*\*security@sacco.ug\*\*.



\### What to include



\- A clear description of the issue.

\- Steps to reproduce, or a proof of concept.

\- The affected component (web, API, worker, integration).

\- The environment (production, staging, local).

\- The impact you believe is possible.

\- Any suggested mitigation (optional).



\### Encrypted reports



If your report contains sensitive details, encrypt it with our PGP key.

Fingerprint and public key are available on request by emailing

`security@sacco.ug` (a plaintext request with a short description is

fine). We rotate keys annually and publish the current fingerprint

internally.



\### Alternative channel



If email is not viable, open a private security advisory via GitHub's

\[Report a vulnerability](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing/privately-reporting-a-security-vulnerability)

feature. We monitor those notifications.



\### Acknowledgement



We acknowledge every report within \*\*72 hours\*\* (business days:

Monday–Friday, East Africa Time). If you have not heard from us in 72

hours, please resend the email; occasionally messages are filtered.



\---



\## 2. Scope



\### In scope



\- The web application (all routes under `/`)

\- The REST API (`/api/v1`)

\- Authentication and session handling

\- Multi-tenancy and cross-tenant isolation

\- The audit log and its integrity

\- Field-level encryption of PII

\- Payment integrations (MTN MoMo, Airtel Money)

\- SMS and USSD integrations

\- The Celery workers and background jobs

\- Container images and CI/CD pipelines

\- Any code in the repository



\### Out of scope



\- Denial of service by volume (please do not run load tests against

&#x20; production).

\- Social engineering of staff or tenants.

\- Physical attacks on data centres (AWS or on-premise).

\- Third-party services we depend on (AWS, MTN, Airtel, Africa's

&#x20; Talking, Cloudflare). Report those to the vendor — but tell us too,

&#x20; so we can assess our exposure.

\- Vulnerabilities in dependencies for which a patch is not yet

&#x20; available and which are not exploitable through our code.

\- Issues that require a rooted or jailbroken device.

\- Self-XSS, clickjacking on pages that already set `X-Frame-Options:

&#x20; DENY`, or content spoofing without a security impact.

\- Missing security headers on non-authenticated marketing pages.

\- Anything requiring a compromised browser or extension.



If you're unsure whether something is in scope, report it and we'll

decide together.



\---



\## 3. Our commitments



\### Investigation



\- We investigate every report that meets the scope above.

\- We keep you informed of our progress.

\- We do not retaliate against good-faith researchers.



\### Timelines



| Stage | Target |

|---|---|

| Acknowledge receipt | 72 hours |

| Initial assessment | 7 days |

| Fix for critical issues | 14 days |

| Fix for high issues | 30 days |

| Fix for medium issues | 90 days |

| Public disclosure (coordinated) | 90 days after fix or mutual agreement |



Timelines are targets, not guarantees. We will communicate promptly

if a fix takes longer.



\### Disclosure



\- We prefer coordinated disclosure. We will work with you on a

&#x20; disclosure date after a fix is deployed.

\- We will credit you in the advisory unless you ask to remain

&#x20; anonymous.

\- We will not disclose your report or your identity without your

&#x20; consent.

\- If a fix is delayed beyond 90 days for a critical issue, we will

&#x20; publish an advisory describing the issue and any available

&#x20; mitigations, even if the fix is not yet complete.



\### Safe harbor



We consider security research conducted in good faith to be

authorized. You will not face legal action from us or our tenants if

you:



\- Do not access, modify, or exfiltrate data belonging to tenants

&#x20; other than your own test tenant.

\- Do not degrade the service for other users.

\- Do not use the vulnerability beyond what is necessary to demonstrate

&#x20; it.

\- Report the issue to us before disclosing it publicly.

\- Comply with the Uganda Data Protection and Privacy Act, 2019, when

&#x20; handling any personal information you encounter.



If you are unsure whether your activity is authorized, ask first:

`security@sacco.ug`.



\### Bug bounty



We do not run a paid bug bounty at this time. We offer recognition in

our advisories and, for exceptional reports, swag and a letter of

appreciation. Do not assume a payment. Do not run paid tests

(automated or human) against production without written permission.



\---



\## 4. What we ask of researchers



\- \*\*Test on staging, not production.\*\* Staging is available for

&#x20; research by arrangement. Production testing requires written

&#x20; authorization.

\- \*\*Use your own test tenant.\*\* Do not attempt to access another

&#x20; tenant's data. If you find that you can, stop and report immediately.

\- \*\*Do not automate at scale.\*\* No scanners, fuzzers, or brute-force

&#x20; tools against production. Targeted manual testing only, and only

&#x20; with permission.

\- \*\*Do not pivot to other systems.\*\* If you compromise an account,

&#x20; demonstrate the impact and stop. Do not attempt to reach other

&#x20; tenants, AWS, or our integrations.

\- \*\*Do not publicly disclose before coordination.\*\* We will work with

&#x20; you on timing.



\---



\## 5. Security controls in place



This is a summary of the controls a reviewer should expect to find.

Details are in `docs/19\_implementation\_document.md` and the ADRs.



\### Authentication



\- Argon2id password hashing (`t=3, m=64MiB, p=4`) — ADR-0007

\- TOTP 2FA required for privileged roles

\- Server-side sessions in Redis with rotation on privilege change —

&#x20; ADR-0008

\- Failed login lockout (5 attempts, 15 minutes)

\- Per-IP and per-user rate limiting on login

\- Anomaly scoring on login (new IP detection)



\### Authorization



\- RBAC with permission strings, deny-by-default

\- Field-level masking of PII for roles that don't need it

\- Step-up authentication (re-enter password) for privileged actions

&#x20; in later phases



\### Multi-tenancy



\- Shared database, `tenant\_id` on every tenant-scoped table

\- Application-level SQLAlchemy filter

\- Postgres Row-Level Security as the hard enforcement layer — ADR-0002

\- `SET LOCAL app.current\_tenant` per transaction — ADR-0012

\- Documented exceptions (`roles`) — ADR-0011



\### Cryptography



\- TLS 1.3 in transit; HSTS preload

\- Field-level encryption with pgcrypto for NIN, phone — ADR-0006

\- HMAC-SHA256 blind index for lookups

\- Encryption keys managed via Vault / AWS Secrets Manager

\- Secrets never in git; `.env` gitignored

\- Password hashes never leave the database



\### Application hardening



\- Content-Security-Policy (strict)

\- `X-Frame-Options: DENY`

\- `X-Content-Type-Options: nosniff`

\- `Referrer-Policy: strict-origin-when-cross-origin`

\- `Permissions-Policy` restricts camera, microphone, geolocation

\- CSRF protection on every state-changing form

\- Input validation on every form and API payload

\- Output escaped by Jinja autoescape

\- SQLAlchemy parameterized queries only (with the documented `SET

&#x20; LOCAL` exception)



\### Audit



\- Hash-chained audit log for every write to sensitive tables

\- Captures actor, tenant, IP, user agent, request ID, before/after

\- Tamper-evident: each row hashes the previous

\- Verifier available (UI in Phase 1)



\### Payment integrations



\- Idempotency keys on MoMo/Airtel callbacks

\- Webhook signature verification

\- Isolated credentials per provider

\- No card data handled (mobile money only)



\### Operations



\- Encrypted backups with pgBackRest, PITR

\- Restore drills quarterly

\- Secrets rotation process (Phase 9)

\- SBOM (CycloneDX) on every release (Phase 9)

\- Signed container images (cosign) (Phase 9)

\- Penetration test annually, plus before GA



\### Compliance



\- Uganda Data Protection and Privacy Act, 2019

\- UMRA Tier 4 regulations

\- IFRS 9 for loan provisioning

\- AML/CFT (FIA) — transaction monitoring, SAR stubs (Phase 9)



\---



\## 6. Known limitations



We list these openly so researchers don't waste time.



\- \*\*Single-region hosting at MVP.\*\* Primary in `af-south-1`. Warm

&#x20; standby in `eu-west-1` is planned for Phase 11. A full regional

&#x20; outage is a known risk.

\- \*\*No WAF at MVP.\*\* Cloudflare is added in Phase 11; until then,

&#x20; application-level rate limits are the primary DDoS mitigation.

\- \*\*No hardware security module (HSM) at MVP.\*\* Master keys live in

&#x20; AWS Secrets Manager or Vault. HSM-backed keys are a Phase 9+

&#x20; consideration.

\- \*\*SMS is not encrypted end-to-end.\*\* SMS is a notification channel,

&#x20; not a data channel. Sensitive information is never sent over SMS.

\- \*\*USSD sessions are short-lived and stateless.\*\* No PII beyond what

&#x20; the user already knows is returned.

\- \*\*The audit log's hash chain is not cryptographically anchored to

&#x20; an external timestamp at MVP.\*\* That is planned for Phase 9

&#x20; (OpenTimestamps or a similar service).



\---



\## 7. Vulnerability disclosure history



We publish advisories for resolved vulnerabilities at

`docs/security/advisories/` (created in Phase 9). Until then, the

directory is empty.



\---



\## 8. Contact



\- \*\*Security reports\*\*: `security@sacco.ug`

\- \*\*General\*\*: `hello@sacco.ug`

\- \*\*Conduct issues\*\*: `conduct@sacco.ug`



PGP key fingerprint available on request.



\---



\## 9. Changelog



| Date | Change |

|---|---|

| Phase 0 | Initial policy adopted |

