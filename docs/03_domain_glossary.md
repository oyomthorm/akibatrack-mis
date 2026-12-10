# Domain Glossary







The vocabulary of SACCO MIS. Terms appear in code, docs, ADRs, and



conversations with tenants and regulators. Use these exact terms to



avoid ambiguity.







Every term lists:







- \*\*What it means.\*\*



- \*\*Where it lives\*\* (table, model, module, config).



- \*\*Who cares\*\* (roles or stakeholders).



- \*\*Notes\*\* where the term has a local variant.







Organized into:







1\. Organizational terms (who and what)



2\. Financial terms (money)



3\. Group Edition terms (informal savings)



4\. Regulatory and compliance terms



5\. Technical terms (platform, not domain)



6\. Acronyms index







---







## 1. Organizational terms







### SACCO







*\*Savings and Credit Cooperative Organization.\*\* A member-owned



financial cooperative regulated in Uganda by the \*\*Uganda Microfinance



Regulatory Authority (UMRA)\*\* under the \*Tier 4 Microfinance



Institutions and Money Lenders Act, 2016\*.







- In our system: a \*\*Tenant\*\* with `edition = "sacco"`.



- Typical size: 100–5,000 members.



- Has formal accounting, KYC, and regulatory reporting obligations.







### Group







*\*Informal savings group.\*\* Umbrella term for VSLAs, SILCs, ROSCAs,



and table-banking groups operating with 10–50 members on a



cycle-and-meeting model.







- In our system: a \*\*Tenant\*\* with `edition = "group"`.



- Sometimes registered with the Ministry of Trade, often not.







### VSLA







*\*Village Savings and Loans Association.\*\* A specific, widely adopted



group methodology (originating in Niger, propagated by CARE) with



fixed rules: weekly or monthly meetings, share purchases, a loan



fund, a social fund, and an end-of-cycle share-out.







- Edition: `group`.



- Cycle length: typically 9–12 months.



- Roles: Chairperson, Secretary, Treasurer, members.







### SILC







*\*Savings and Internal Lending Community.\*\* A savings-group



methodology similar to VSLA, originally developed by CRS, common in



Uganda's northern and eastern regions. Functionally similar to VSLA



for our purposes; the workflow differences are configurable per



tenant.







### ROSCA







*\*Rotating Savings and Credit Association.\*\* A group where each member



contributes a fixed amount at each meeting and the entire pot rotates



to one member per cycle until everyone has received it once.







- Edition: `group`.



- Different from VSLA: the payout order is determined at the start,



&#x20; not driven by loans.



- Our system supports it as a group variant with `payout\_mode =



&#x20; "rotating"` (Phase 6).







### Table banking







A savings model common in Kenya and western Uganda where members meet



monthly and borrow immediately from the pooled collection, repaying



with interest at the next meeting.







- Edition: `group`.



- Configurable as an interest method in the group loan product.







### Tenant







A single customer of the platform — a SACCO or a Group.







- Table: `tenants`.



- Has a `slug` (subdomain), `edition` (`sacco` / `group` / `hybrid`),



&#x20; `plan`, `status`, and `data\_region`.



- The tenant is the root of every row in every tenant-scoped table:



&#x20; every such row carries `tenant\_id`.







### Edition







The type of a tenant. One of:







- `sacco` — full accounting, IFRS 9, regulatory returns.



- `group` — cycle-based, meeting-centric, share-out.



- `hybrid` — a SACCO that runs group-style products alongside formal



&#x20; ones.







- Column: `tenants.edition`.



- Drives which UI and features a tenant sees.







### Plan







A subscription tier. One of `free`, `standard`, `premium`,



`enterprise`.







- Column: `tenants.plan`.



- Plans gate features (max members, custom domain, API access) and are



&#x20; defined in `app/platform/tenants/services/plan\_service.py`.







### Branch







A physical or logical location of a SACCO.







- Table: `branches`.



- A SACCO may have one head office and several branches.



- Users are assigned to a branch; some transactions are scoped to it.



- Phase 1 adds full CRUD.







### Role







A named permission set. Two kinds:







1\. \*\*System roles\*\* — the standard 10 roles, shared by every tenant



&#x20;  (`tenant\_admin`, `manager`, `accountant`, `loan\_officer`, `teller`,



&#x20;  `auditor`, `member`, `group\_chair`, `group\_secretary`,



&#x20;  `group\_treasurer`). Stored in `roles` with `tenant\_id = NULL`.



2\. \*\*Custom roles\*\* — per-tenant roles (Phase 2+).







See ADR-0011 for why system roles are not RLS-protected.







### Permission







A string like `savings.deposit` or `loan.approve`. Declared per



blueprint in `permissions.py`; mapped to roles centrally in



`app/core/security/rbac.py`.







### User







A staff account that logs into the system.







- Table: `users`.



- Has a role, a tenant, optionally a branch, and TOTP 2FA.



- Not to be confused with a \*\*Member\*\* (below), who has no login by



&#x20; default.







---







## 2. Financial terms — SACCO Edition







### Member







An individual, group, or institution that holds savings or shares in a



SACCO.







- Table: `members`.



- Identified by a per-tenant auto-generated `member\_no`



&#x20; (`SACCO/<branch>/<year>/<seq>`).



- Has KYC (NIN, photo, next of kin, beneficiaries).



- Distinct from a \*\*User\*\*. A member may also be a user (e.g. a board



&#x20; member), but usually is not.







### NIN







*\*National Identification Number.\*\* Uganda's national ID number,



14 characters, format `CM1234567ABCD` (2 letters, 7 digits, 3



alphanumeric).







- Stored encrypted: `members.nin\_enc` (BYTEA) + `members.nin\_hash`



&#x20; (blind index).



- Validated against the NIRA service in Phase 8.



- See ADR-0006 for the encryption design.







### Next of kin







A person the member designates to be contacted in case of emergency.







- Table: `next\_of\_kin` (Phase 2).







### Beneficiary







A person designated to receive the member's savings or shares in case



of death.







- Table: `beneficiaries` (Phase 2).



- Has a `percentage` (all beneficiaries for a member sum to 100%).







### Savings account







A per-member account that holds money deposited with the SACCO.







- Table: `savings\_accounts` (Phase 3).



- Has a `product\_id` (Ordinary, Fixed Deposit, Target, Children),



&#x20; a balance, and a status.







### Savings product







A configurable template for savings accounts.







- Table: `savings\_products` (Phase 3).



- Defines interest rate, interest method, minimum balance, and



&#x20; withdrawal rules.







### Savings transaction







A single movement in a savings account.







- Table: `savings\_transactions` (Phase 3, partitioned by month).



- Types: `deposit`, `withdrawal`, `interest`, `fee`, `adjustment`,



&#x20; `reversal`.







### Shares







Capital contributed by a member to the SACCO's share capital.



Distinct from savings: shares are equity, savings are a liability.







- Table: `share\_accounts` + `share\_transactions` (Phase 3).



- A member must hold a minimum number of shares to qualify for a



&#x20; loan.







### Dividend







A distribution of the SACCO's surplus to members, proportional to



their shareholding (patronage).







- Declared annually by the board.



- Computed and distributed via a background job (Phase 3).







### Loan







Money lent by the SACCO to a member, to be repaid with interest.







- Table: `loans`.



- Statuses: `submitted`, `appraised`, `approved`, `rejected`,



&#x20; `disbursed`, `active`, `closed`, `written\_off`.



- See \*\*Loan lifecycle\*\* below.







### Loan product







A configurable template for loans.







- Table: `loan\_products` (Phase 4).



- Defines min/max amount, interest rate, interest method, term range,



&#x20; penalty rate, collateral requirement.







### Interest method







How interest is calculated on a loan.







- `declining` — interest accrues on the outstanding principal only



&#x20; (reducing balance).



- `flat` — interest is calculated on the original principal for the



&#x20; full term, then divided across installments.



- `amortized` — same math as declining with equal installment



&#x20; amounts; the term "amortized" in our system implies an EMI-style



&#x20; schedule.







### Loan schedule







The list of installments for a loan, generated at disbursement.







- Table: `loan\_schedules`.



- Each row: installment number, due date, principal due, interest



&#x20; due, total due, amount paid, status.







### Guarantor







A member who pledges to repay part of another member's loan if the



borrower defaults.







- Table: `loan\_guarantors`.



- Guaranteed amount is locked against the guarantor's savings



&#x20; balance.







### Collateral







An asset pledged as security for a loan.







- Table: `loan\_collaterals`.



- Types: land, vehicle, savings, livestock, other.







### Repayment







A payment by the borrower against a loan.







- Table: `loan\_repayments`.



- Allocated in order: \*\*penalty → interest → principal\*\*.







### Penalty







A charge applied when a loan installment is overdue.







- Computed daily on the outstanding overdue amount.



- Rate is per product (`loan\_products.penalty\_rate`).







### Arrears







The amount overdue on a loan.







- Aging buckets: 30, 60, 90, 180+ days.



- Reported as \*\*PAR\*\* (below).







### PAR







*\*Portfolio at Risk.\*\* The percentage of the outstanding loan



portfolio that is overdue by more than a given number of days.







- Standard reporting: PAR 30, PAR 60, PAR 90.



- Denominator: total outstanding balance of active loans.



- Numerator: outstanding balance of installments overdue by > N days.







### Provisioning







The accounting practice of setting aside a reserve for loans likely



to become unrecoverable.







- Follows IFRS 9 (below).



- Expense account: `5030 Loan Loss Provision`.







### IFRS 9







*\*International Financial Reporting Standard 9.\*\* A standard that



requires loans to be classified into three stages and for expected



credit losses to be recognized accordingly.







- Stage 1: performing — 12-month expected credit loss.



- Stage 2: significant increase in credit risk — lifetime ECL.



- Stage 3: credit-impaired — lifetime ECL, interest on net carrying



&#x20; amount.







Implemented in Phase 4 (`provisioning\_service.py`).







### Write-off







The accounting action of removing an unrecoverable loan from the



books.







- Status: `written\_off`.



- Requires maker-checker approval (Phase 4).







### Interest accrual







Periodic crediting of interest to savings accounts.







- Runs nightly via Celery Beat (Phase 3).



- Methods: flat, average balance, tiered.







### Passbook







A physical booklet given to a member that records deposits and



withdrawals.







- Our system prints a page for it (Phase 3).







### Member statement







A periodic summary of a member's savings, shares, and loans.







- Rendered as PDF (Phase 2).







---







## 3. Financial terms — Group Edition







### Cycle







A fixed period (typically 12 months) during which a group operates.



Everything in the Group Edition is scoped to a cycle.







- Table: `groups\_cycles` (Phase 6).



- Starts with an opening balance and ends with a share-out.







### Meeting







A scheduled gathering of the group, usually weekly or monthly.







- Table: `groups\_meetings` (Phase 6).



- Has an opening balance, closing balance, cash count, and variance.



- Cannot be closed unless the cash box reconciles (variance = 0).







### Attendance







A record that a member attended a meeting.







- Table: `groups\_attendance` (Phase 6).



- Drives attendance-based fines.







### Fines







Small charges applied for:



- Late arrival to a meeting



- Absence



- Phone ringing during a meeting



- Other configurable offenses







- Table: `groups\_fines` (Phase 6).



- Fine types are configured per group in `groups\_fine\_types`.







### Social fund







A pool of money contributed by group members and used for emergencies



or community needs. Not shared out at cycle end.







- Table: `groups\_social\_fund\_txns` (Phase 6).







### Welfare fund







Similar to social fund but earmarked for funeral and birth expenses.







- Table: `groups\_welfare\_fund\_txns` (Phase 6).







### Share-out







The distribution of the group's assets to members at the end of a



cycle.







- Table: `groups\_shareouts` (Phase 6).



- Formula: `savings + interest\_share + fines\_share - loans\_outstanding



&#x20; - fines\_owed`.



- Must satisfy: sum of payouts = closing cash balance.







### Cash box







The physical box holding the group's cash between meetings.







- Reconciled at the end of every meeting.



- Represented by a cash session in the system.







### Group position







A role held within the group for a cycle:



chairperson, secretary, or treasurer.







- Table: `groups\_positions` (Phase 6).



- Rotated by election at the start of each cycle.







### Secretary (of a group)







The person who operates the app on behalf of the group. Typically



holds the phone and enters transactions at meetings.







- Role: `group\_secretary`.







### Treasurer (of a group)







The person who holds the cash box and reconciles with the app at each



meeting.







- Role: `group\_treasurer`.







---







## 4. Regulatory and compliance terms







### UMRA







*\*Uganda Microfinance Regulatory Authority.\*\* The regulator for



Tier-4 microfinance institutions, including SACCOs.







- Our system produces its quarterly regulatory returns (Phase 9).







### Ministry of Trade







The Ministry of Trade, Industry and Cooperatives, which registers



cooperative societies.







- Annual return export (Phase 9).







### Tier 4







The regulatory class under the \*Tier 4 Microfinance Institutions and



Money Lenders Act, 2016\*. Tier 4 covers SACCOs, MFIs, and money



lenders.







### DPA 2019







*\*Data Protection and Privacy Act, 2019.\*\* Uganda's data-protection



law.







- Requires consent for processing personal data, DSR endpoints, and



&#x20; breach notification within 72 hours.



- Our compliance module (Phase 9) implements these.







### DSR







*\*Data Subject Request.\*\* A request from an individual to access,



correct, or delete their personal data.







- Tracked in `dsr\_requests` (Phase 9).







### Consent log







A record of a member's consent to processing.







- Table: `consent\_log` (Phase 9).







### AML / CFT







*\*Anti-Money Laundering / Combating the Financing of Terrorism.\*\*



Uganda's Financial Intelligence Authority (FIA) regulations.







- Our system monitors transactions and generates SAR stubs (Phase 9).







### SAR







*\*Suspicious Activity Report.\*\* A report to the FIA about a



transaction or pattern of transactions that may indicate money



laundering.







### KYC







*\*Know Your Customer.\*\* The process of identifying and verifying a



member.







- In our system: NIN, photo, signature, next of kin, beneficiaries.







### ECL







*\*Expected Credit Loss.\*\* The IFRS 9 measure of how much of a loan



portfolio is expected to be uncollectible.







### Maker-checker







A control requiring two users to complete a transaction: one to



initiate, another to approve. Prevents unilateral high-value actions.







- Implemented via approval thresholds per role (Phase 3+).



- Default threshold: UGX 1,000,000 per tenant, configurable.







---







## 5. Technical terms







These are not domain concepts. They are how the platform is built.



Documented here because the docs use them without explanation.







### Tenant context







The currently-active tenant for a request, resolved from JWT, header,



subdomain, custom domain, or dev fallback.







- Stored in a contextvar (`app/core/tenancy/context.py`).



- Set by `resolve\_tenant()` in `app/core/tenancy/resolver.py`.







### RLS







*\*Row-Level Security.\*\* A Postgres feature that restricts which rows a



query returns, based on a session setting.







- Every tenant-scoped table has an RLS policy.



- The setting is `app.current\_tenant`.



- See ADR-0002.







### `app.current\_tenant`







The Postgres session setting that RLS policies consult.







- Set per transaction by `SET LOCAL app.current\_tenant = <int>`.



- See ADR-0012 for why we use interpolation instead of a bind



&#x20; parameter.







### Blind index







A keyed hash of a value used for equality lookups on an encrypted



column.







- HMAC-SHA256 with a per-tenant key.



- Stored alongside the ciphertext: `nin\_enc` + `nin\_hash`.



- See ADR-0006.







### Audit log







A tamper-evident record of every write to a sensitive table.







- Table: `audit\_log`.



- Hash-chained: each row contains the hash of the previous row.



- See `docs/08\_security.md` for details.







### Hash chain







A sequence where each entry includes the hash of the previous entry.



Any modification to a past entry invalidates every later hash.







### Contextvar







A Python construct (`contextvars.ContextVar`) for per-task or



per-request global state.







- Used to hold the current tenant and tenant id.



- See `app/core/tenancy/context.py`.







### Blueprint







Flask's mechanism for grouping routes and templates into a module.







- Every feature is a blueprint.



- See `docs/18\_blueprint\_conventions.md`.







### Signal







A `blinker` event published by one module and subscribed to by



another, for side effects without direct coupling.







- Declared in `app/signals.py`.







### Service







A function or class that contains business logic, separate from HTTP



handling.







- Lives in `<blueprint>/services/<name>\_service.py`.







### Repository







An abstraction over DB access (Phase 3+).







- Lives in `app/core/repositories/` or `<blueprint>/repositories/`.







### Celery







A distributed task queue. Used for background work: interest accrual,



SMS sending, report generation, reconciliation.







- Configured in `app/extensions.py:celery\_init\_app`.



- Tasks live in `app/tasks/`.







### Beat







The Celery scheduler. Runs periodic tasks (nightly interest,



reminders, partition creation).







### PgBouncer







A connection pooler for Postgres, sitting between the app and the



database. Uses transaction mode.







### Read replica







A secondary Postgres server kept in sync via WAL streaming,



serving read-only traffic. Used for reports and dashboards.







### Partition







A Postgres table split into child tables by a range of values,



typically a date range. High-volume tables use monthly partitions.







### PITR







*\*Point-in-Time Recovery.\*\* Restoring a database to an exact moment,



using WAL archives and full backups.







### Idempotency







A property of an operation where repeating it has the same effect as



performing it once.







- Required for payment callbacks: MoMo and Airtel retry deliveries.



- Implemented via a unique key on the callback's `external\_ref`.







### Webhook







An HTTP callback from an external system (MoMo, Airtel, Africa's



Talking) to our server, signalling an event.







### USSD







*\*Unstructured Supplementary Service Data.\*\* A protocol for



interactive menus on a feature phone, without an app or internet.







- Format: `\*XXX\*Y#`.



- Implemented via the Africa's Talking USSD gateway (Phase 8).







### SMS sender ID







A short alphanumeric string that appears as the sender of an SMS.







- Per-tenant (requires UCC approval).



- Config: `AFRICASTALKING\_SENDER`.







### S3







*\*Simple Storage Service.\*\* Amazon's object storage, or a compatible



implementation (MinIO).







- Used for member document uploads.



- Accessed via presigned URLs (temporary, signed download links).







---







## 6. Acronym index







| Acronym | Expansion |



|---|---|



| ADR | Architecture Decision Record |



| AML | Anti-Money Laundering |



| API | Application Programming Interface |



| AWS | Amazon Web Services |



| BYTEA | Binary data type in Postgres |



| CFT | Combating the Financing of Terrorism |



| CI/CD | Continuous Integration / Continuous Delivery |



| CRUD | Create, Read, Update, Delete |



| CSP | Content Security Policy |



| CSRF | Cross-Site Request Forgery |



| DPA | Data Protection Act (2019, Uganda) |



| DSR | Data Subject Request |



| ECL | Expected Credit Loss |



| EKS | Elastic Kubernetes Service |



| EMI | Equated Monthly Installment |



| FIA | Financial Intelligence Authority (Uganda) |



| GL | General Ledger |



| HMAC | Hash-based Message Authentication Code |



| HSTS | HTTP Strict Transport Security |



| IFRS | International Financial Reporting Standards |



| JWT | JSON Web Token |



| K8s | Kubernetes |



| KYC | Know Your Customer |



| MFI | Microfinance Institution |



| MIS | Management Information System |



| MoMo | Mobile Money |



| NIN | National Identification Number |



| NIRA | National Identification and Registration Authority |



| PAR | Portfolio at Risk |



| PDPO | Personal Data Protection Office (Uganda) |



| PITR | Point-in-Time Recovery |



| PII | Personally Identifiable Information |



| RBAC | Role-Based Access Control |



| RLS | Row-Level Security |



| ROSCA | Rotating Savings and Credit Association |



| SaaS | Software as a Service |



| SACCO | Savings and Credit Cooperative Organization |



| SAR | Suspicious Activity Report |



| SILC | Savings and Internal Lending Community |



| SMS | Short Message Service |



| SQL | Structured Query Language |



| TIN | Taxpayer Identification Number |



| TOTP | Time-based One-Time Password |



| UCC | Uganda Communications Commission |



| UMRA | Uganda Microfinance Regulatory Authority |



| USSD | Unstructured Supplementary Service Data |



| VSLA | Village Savings and Loans Association |



| WAL | Write-Ahead Log (Postgres) |







---







## 7. Naming conventions in the codebase







| Concept | Code form | Example |



|---|---|---|



| A domain entity | Singular PascalCase model | `Member`, `Loan` |



| A table | Plural snake\_case | `members`, `loans` |



| A column | snake\_case | `member\_no`, `interest\_rate` |



| An encrypted field | `<name>\_enc` | `nin\_enc` |



| A blind index | `<name>\_hash` | `nin\_hash` |



| A permission | `resource.action` | `savings.deposit` |



| A signal | `resource.event` | `savings.deposited` |



| A service | `resource\_service.py` | `member\_service.py` |



| A blueprint | singular noun | `members`, `loans` |



| A route prefix | plural noun | `/members`, `/loans` |



| A test | `test\_<behavior>.py` | `test\_deposit\_withdraw.py` |







---







## 8. Terms we deliberately avoid







Some words are ambiguous in this domain and we use precise ones



instead:







| Ambiguous term | Preferred term | Why |



|---|---|---|



| "Account" | "Savings account" or "GL account" | Too broad |



| "Customer" | "Member" or "Tenant" | Two distinct roles |



| "Transaction" | "Savings transaction", "GL entry", "Payment" | Different layers |



| "Payment" | Same, but reserve for money movement against an external provider | Avoid overloading |



| "Fee" | "Fines" (group) or "Fees \& Charges" (GL account) | Group fines are distinct from bank fees |



| "Box" | "Cash box" | Always qualifies as a physical thing |



| "Owner" | "Tenant" or "Member" | Ambiguous ownership |



| "Bank" | "Bank account" (external) or "GL account" (internal) | Avoid confusion |







---







## 9. References







- `docs/19\_implementation\_document.md` — the system design



- `docs/07\_multi\_tenancy.md` — tenancy



- `docs/08\_security.md` — security



- `docs/18\_blueprint\_conventions.md` — blueprint layout



- `docs/adr/` — architecture decisions



- Uganda \*Tier 4 Microfinance Institutions and Money Lenders Act, 2016\*



- Uganda \*Data Protection and Privacy Act, 2019\*



- IFRS 9



