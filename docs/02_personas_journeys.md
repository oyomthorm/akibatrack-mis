# Personas and User Journeys







Who uses SACCO MIS, what they need, and how their day flows through



the system. This document guides UI, permissions, and phasing.







For role-permission mapping see `docs/08\_security.md` §4. For the



module map see `docs/19\_implementation\_document.md` §7.







---







## 1. How to read this document







Each persona includes:







- \*\*Context\*\* — where they work and on what device.



- \*\*Goals\*\* — what they're trying to achieve.



- \*\*Pains\*\* — what makes their day hard today.



- \*\*Journey\*\* — a concrete walk-through with SACCO MIS.



- \*\*Key screens\*\* — the templates that matter most.



- \*\*Success measure\*\* — how we know we've helped.







Personas are ordered from most-used (teller) to least-used (regulator).







---







## 2. Persona map







```



&#x20;                    ┌────────────────────┐



&#x20;                    │   PLATFORM STAFF   │



&#x20;                    │  (our employees)   │



&#x20;                    └──────────┬─────────┘



&#x20;                               │



&#x20;       ┌───────────────────────┼───────────────────────┐



&#x20;       │                       │                       │



&#x20; ┌─────▼─────┐          ┌──────▼──────┐         ┌──────▼──────┐



&#x20; │  SACCO    │          │   GROUP     │         │   MEMBER    │



&#x20; │  EDITION  │          │   EDITION   │         │ SELF-SERVE  │



&#x20; └─────┬─────┘          └──────┬──────┘         └──────┬──────┘



&#x20;       │                       │                       │



&#x20;       │                       │                       │



&#x20;  ┌────┴────┬─────┐       ┌────┴────┐             ┌────┴────┐



&#x20;  │         │     │       │         │             │         │



&#x20;Manager  Teller  Loan    Secretary Treasurer    Member   (USSD



&#x20;Accountant      Officer                         Portal   + SMS)



&#x20;Auditor



```







---







## 3. SACCO Edition personas







### 3.1 Sarah — SACCO Manager







*\*Context\*\*







- 42 years old, 15 years in the SACCO movement.



- Runs a 1,800-member SACCO in Mbarara with 3 branches and 11 staff.



- Uses a desktop in the head office; also checks her phone in the



&#x20; evenings.



- Reads the UMRA circulars, sits on the board, answers to the



&#x20; AGM.







*\*Goals\*\*







- Grow membership and savings.



- Keep the loan book healthy (PAR < 5%).



- Pass UMRA inspections with no findings.



- Know the numbers \*today\*, not next week.







*\*Pains today\*\*







- Monthly reports take her accountant 3 days.



- She can't see branch performance without calling each manager.



- Loan approvals sit in a WhatsApp group and lose context.



- She finds out about PAR problems after they're already serious.







*\*Journey — Monday morning\*\*







1\. \*\*06:30\*\* — Opens SACCO MIS on her phone at home.



&#x20;  Dashboard shows: yesterday's collections, today's expected



&#x20;  repayments, current PAR 30, member count vs last month.



2\. \*\*07:15\*\* — Drives to the office.



3\. \*\*08:00\*\* — Reviews the loan approval queue. Three applications



&#x20;  waiting. She sees each applicant's savings history, previous



&#x20;  loans, guarantors, and the loan officer's notes. Approves two,



&#x20;  refers one to the credit committee.



4\. \*\*10:00\*\* — Receives an SMS alert from the system: "PAR 60 crossed



&#x20;  4.2%. Five loans newly overdue." She clicks through to the arrears



&#x20;  report, sees the five members, and assigns follow-up to the loan



&#x20;  officer.



5\. \*\*14:00\*\* — The accountant asks about the cash position. Sarah



&#x20;  opens the dashboard and reads the consolidated balance across the



&#x20;  3 branches and 2 bank accounts. No spreadsheets involved.



6\. \*\*18:00\*\* — Before leaving, she exports a PDF for the branch



&#x20;  managers' weekly meeting. It's already generated; she just



&#x20;  downloads it.







*\*Key screens\*\*







- `dashboard/sacco.html` — role-specific KPIs



- `loans/approval.html` — approval queue with full context



- `loans/arrears.html` — aging report



- `reports/portfolio.html` — PAR and portfolio



- `accounting/balance\_sheet.html` — cash position







*\*Success measure\*\*







- Zero surprise findings at UMRA inspection.



- Weekly reports available Monday morning without manual work.







---







### 3.2 James — Teller







*\*Context\*\*







- 26 years old, two years at the SACCO, first job out of school.



- Sits at the counter 6 hours a day. Works on a shared desktop.



- Uses a smartphone personally but doesn't think of himself as



&#x20; "technical."



- Deals with 30–60 member transactions per day at peak.







*\*Goals\*\*







- Get each member served quickly and correctly.



- End the day with the cash box reconciled (zero variance).



- Not get blamed for a mistake.







*\*Pains today\*\*







- Two books (savings + passbook) that don't always agree.



- Manual receipts that are easy to lose.



- End-of-day reconciliation takes 30 minutes.



- When a member asks "what's my balance?", he has to flip pages.







*\*Journey — a normal Wednesday\*\*







1\. \*\*08:15\*\* — Opens the day. Clicks "Open cash session", enters the



&#x20;  opening cash count. Gets a receipt number.



2\. \*\*08:30\*\* — First member arrives: "Deposit 200,000."



&#x20;  - Search box: types the member number, gets the member card.



&#x20;  - Clicks \*\*Deposit\*\*, enters amount, confirms channel = Cash.



&#x20;  - System posts to savings + GL, prints a receipt, sends SMS to



&#x20;    the member, and updates the passbook view.



&#x20;  - \*\*Total time: 40 seconds.\*\*



3\. \*\*09:00–12:00\*\* — 20 more transactions. Some deposits, some



&#x20;  withdrawals. A withdrawal above the threshold triggers



&#x20;  maker-checker — James sees "Awaiting manager approval" and moves



&#x20;  to the next member.



4\. \*\*12:00\*\* — Lunch.



5\. \*\*13:00–16:00\*\* — More transactions. A MoMo deposit arrives



&#x20;  automatically; the system credits the member's savings account



&#x20;  and sends an SMS. James sees it in "Today's transactions."



6\. \*\*16:30\*\* — Clicks \*\*Close cash session\*\*. The system shows the



&#x20;  expected closing balance from today's movements. James counts



&#x20;  the physical cash, enters the count, and the system confirms



&#x20;  "Variance: 0".



7\. \*\*16:40\*\* — Prints the session report, files it. Goes home.







*\*Key screens\*\*







- `savings/transactions/deposit.html` — 3-field fast form



- `savings/transactions/withdraw.html`



- `savings/transactions/receipt.html` — printable



- `cash/session\_open.html` / `cash/session\_close.html`



- `savings/passbook.html`







*\*Success measure\*\*







- Average deposit time under 60 seconds.



- Zero end-of-day variances in the first month.







---







### 3.3 David — Loan Officer







*\*Context\*\*







- 33 years old, 5 years at the SACCO.



- Spends mornings in the office, afternoons visiting members who



&#x20; are in arrears or applying for loans.



- Uses a tablet in the field, sometimes in areas with 2G.



- Measured on loan recovery rate.







*\*Goals\*\*







- Keep portfolio quality high (low PAR).



- Reduce time from application to disbursement.



- Reach members before they fall into deep arrears.







*\*Pains today\*\*







- Loan appraisals on paper; easy to lose information.



- No easy way to see a member's full history at a glance.



- Follow-up on arrears is manual.







*\*Journey — Thursday\*\*







1\. \*\*09:00\*\* — Opens loan applications queue. Five new applications



&#x20;  from yesterday.



2\. \*\*09:15\*\* — Opens the first: Alice, member since 2019, three



&#x20;  previous loans all repaid on time. Requests UGX 2,000,000 over



&#x20;  12 months for school fees.



&#x20;  - Sees her savings balance (UGX 850,000), shares (UGX 300,000),



&#x20;    and guarantors offered.



&#x20;  - The system shows a "preliminary schedule" — EMI UGX 183,000.



&#x20;  - He adds appraisal notes, uploads Alice's payslip, submits for



&#x20;    manager approval.



3\. \*\*10:00\*\* — Second applicant has a history of late payments. System



&#x20;  flags it. He writes a note recommending decline and refers to



&#x20;  the committee.



4\. \*\*11:30\*\* — Reviews the arrears list. The system segments by aging



&#x20;  bucket. He works through the 30–60 day bucket first — highest



&#x20;  recovery odds.



5\. \*\*13:00\*\* — Leaves for the field with his tablet. On the way, he



&#x20;  opens the app on a 2G connection; pages load in under 2 seconds



&#x20;  because templates are small and images are lazy.



6\. \*\*14:00\*\* — Visits Mrs. Kansiime, 90 days overdue. Shows her the



&#x20;  schedule on the tablet. She pays UGX 150,000 by MoMo on the spot.



&#x20;  He clicks \*\*Record repayment\*\*, selects MoMo as channel, waits



&#x20;  3 seconds for the callback, confirms the allocation (penalty →



&#x20;  interest → principal).



7\. \*\*16:00\*\* — Visits a new applicant. Uses the "Quick apply" screen



&#x20;  — enters just the essentials; full details can be added later.



8\. \*\*17:00\*\* — Back at the office. Reviews the day's arrears



&#x20;  payments. Two members paid; three promised to pay this week



&#x20;  (he logs their promises in the notes field).







*\*Key screens\*\*







- `loans/list.html` — filter by status



- `loans/appraisal.html` — full context on one screen



- `loans/arrears.html` — aging buckets, sortable



- `loans/repay.html` — quick repayment



- `members/detail.html` — full member history







*\*Success measure\*\*







- PAR 30 down from 8% to < 5% in 6 months.



- Average application → disbursement time < 48 hours.







---







### 3.4 Grace — Accountant







*\*Context\*\*







- 45 years old, 20 years of accounting experience, CPA(U).



- Runs the books for a 2,500-member SACCO.



- Works on a desktop, loves her spreadsheets, skeptical of new



&#x20; software until proven.



- Reports to the manager, the board, and UMRA.







*\*Goals\*\*







- Accurate, reconciled books at all times.



- Month-end close in one day, not one week.



- Clean UMRA quarterly returns.



- Zero audit adjustments.







*\*Pains today\*\*







- Manual GL entries duplicated from subsidiary ledgers.



- Bank reconciliation is a two-day job each month.



- UMRA template fills are manual and error-prone.







*\*Journey — month-end close\*\*







1\. \*\*Day 1, 08:00\*\* — Runs \*\*Trial Balance\*\* for the month. It



&#x20;  matches the subledgers automatically (savings, shares, loans,



&#x20;  cash). Dr = Cr.



2\. \*\*09:00\*\* — Runs \*\*P\&L\*\* and \*\*Balance Sheet\*\*. Compares to last



&#x20;  month. Variances are within expectations.



3\. \*\*10:00\*\* — Exports a PDF for the board pack.



4\. \*\*11:00\*\* — Reviews unreconciled bank items. Uploads the bank



&#x20;  statement (CSV or OFX). The reconciliation UI suggests matches;



&#x20;  she confirms 90% in a few clicks and investigates the remaining



&#x20;  5 items manually.



5\. \*\*Afternoon\*\* — Reviews GL accounts with unusual movements.



&#x20;  Corrects via adjusting journal entries, each requiring the



&#x20;  manager's counter-approval (maker-checker).



6\. \*\*Day 2\*\* — Generates the UMRA quarterly return from the



&#x20;  Reports module. The system fills the template from the current



&#x20;  books. She reviews, adjusts the narrative sections, exports to



&#x20;  Excel.



7\. \*\*Sign-off\*\* — Files the return. Downloads the same period's



&#x20;  audit trail for the internal auditor.







*\*Key screens\*\*







- `accounting/trial\_balance.html`



- `accounting/profit\_loss.html`



- `accounting/balance\_sheet.html`



- `accounting/bank\_reconciliation.html`



- `reports/umra\_return.html`



- `audit/list.html` — filter by date, entity, actor







*\*Success measure\*\*







- Month-end close in 1 day (vs 5–7 before).



- Zero audit adjustments.







---







### 3.5 Michael — Auditor (internal or external)







*\*Context\*\*







- 38 years old, external auditor hired by the board once a year.



- Visits the SACCO office for a week. Gets read-only access to



&#x20; everything.



- Focused on: completeness, existence, valuation, and any signs of



&#x20; fraud.







*\*Goals\*\*







- Obtain sufficient evidence efficiently.



- Verify that records cannot be altered silently.







*\*Pains today\*\*







- Paper-based systems make sampling expensive.



- Cannot prove that a record hasn't been changed after the fact.







*\*Journey — audit week\*\*







1\. \*\*Monday 09:00\*\* — Logs in with role `auditor`. Sees everything



&#x20;  read-only; cannot post anything.



2\. \*\*Monday 10:00\*\* — Pulls the Trial Balance and the subledgers



&#x20;  for the audit period. Exports to Excel.



3\. \*\*Monday afternoon\*\* — Samples 40 loan transactions. For each,



&#x20;  opens the audit log and confirms the entry was created by a real



&#x20;  user at a recorded timestamp, with an intact hash chain.



4\. \*\*Tuesday\*\* — Verifies the hash chain from January 1 to today.



&#x20;  Every row links to the previous; no gaps, no breaks.



5\. \*\*Wednesday\*\* — Reviews manual journal entries. Each has a maker



&#x20;  and a checker. Reviews the reversal notes for the two entries



&#x20;  that were reversed in March.



6\. \*\*Thursday\*\* — Tests cash: compares teller session reports to the



&#x20;  cash book and to the bank.



7\. \*\*Friday\*\* — Writes the audit memo. No findings on data



&#x20;  integrity.







*\*Key screens\*\*







- `audit/list.html` with filters



- `audit/detail.html` — before/after JSON



- `audit/verify.html` — hash-chain verification



- `accounting/trial\_balance.html`



- `reports/portfolio.html`







*\*Success measure\*\*







- Auditor can complete fieldwork without asking IT for anything.



- No data-integrity findings.







---







## 4. Group Edition personas







### 4.1 Alice — Group Secretary







*\*Context\*\*







- 34 years old, member of a 28-woman VSLA in Kasese.



- Works from her personal Android phone (2 years old, 3G



&#x20; connection, \~20 MB/day data budget).



- Runs the group's weekly meeting on the phone while the members



&#x20; watch.



- Has never used accounting software; is comfortable with WhatsApp



&#x20; and mobile money.







*\*Goals\*\*







- Record everyone's contributions and loans correctly during the



&#x20; meeting.



- End each meeting with the cash box reconciled.



- Not have to answer "but I paid!" the following week.







*\*Pains today\*\*







- Paper register that runs out of pages.



- Arithmetic errors when summing contributions.



- Arguments when someone's balance is disputed.



- Hard to reconstruct the year's history at share-out time.







*\*Journey — a Saturday meeting\*\*







1\. \*\*10:00\*\* — Members arrive. Alice opens SACCO MIS on her phone,



&#x20;  selects the group, taps \*\*Today's meeting\*\*.



2\. \*\*10:05\*\* — Marks attendance on a grid. Two members absent —



&#x20;  taps their names, system records "absent" for them.



3\. \*\*10:10\*\* — Starts collection. For each member in turn:



&#x20;  - Taps the member's name.



&#x20;  - Enters their savings contribution (fixed UGX 5,000 + any



&#x20;    additional voluntary amount).



&#x20;  - Taps \*\*Record\*\*.



&#x20;  - The system adds a row to today's collection, updates the



&#x20;    member's balance, and prints (via Bluetooth printer) a receipt.



&#x20;  - \*\*Total: 15 seconds per member.\*\*



4\. \*\*10:40\*\* — Collections done. System shows total collected today.



5\. \*\*10:45\*\* — Loan repayments. Three members owe this week. Alice



&#x20;  finds them in the "Due this week" list and records their



&#x20;  payments.



6\. \*\*11:00\*\* — One member applies for a new loan. Alice taps



&#x20;  \*\*New loan\*\*, enters amount and term, gets two guarantors by



&#x20;  tapping their names (the system checks their savings balance



&#x20;  covers the guarantee), submits for the group chair's approval.



7\. \*\*11:15\*\* — Fines. Two members were late; one had a phone ring



&#x20;  during the meeting. Alice records the fines from a configurable



&#x20;  catalog.



8\. \*\*11:30\*\* — Cash count. The system shows the expected closing



&#x20;  balance. The treasurer counts the physical cash. Alice enters



&#x20;  the count. System: "Variance: 0". Meeting close allowed.



9\. \*\*11:35\*\* — Meeting ends. Alice prints the meeting sheet on the



&#x20;  Bluetooth printer for the minutes. Emails a copy to the group's



&#x20;  chairperson.



10\. \*\*Afternoon\*\* — Sends an SMS to all members with the meeting



&#x20;   summary (optional, sent from the app).







*\*Key screens\*\*







- `group/meetings/conduct.html` — the whole meeting on one screen



- `group/meetings/attendance.html`



- `group/meetings/collections.html`



- `group/meetings/fines.html`



- `group/meetings/close.html`



- `group/passbook.html` — printable







*\*Success measure\*\*







- Weekly meeting workflow in under 45 minutes.



- Zero cash discrepancies.



- Members stop disputing balances.







---







### 4.2 Betty — Group Treasurer







*\*Context\*\*







- 51 years old, keeps the group's cash box.



- Not a smartphone power user; the secretary operates the app.



- Counts the cash after each meeting.







*\*Goals\*\*







- Trust that the app's numbers match the physical cash.



- Have a printable summary she can sign.







*\*Journey — meeting close\*\*







1\. Secretary announces the total.



2\. Betty counts the cash box. She writes the number on a slip.



3\. Secretary enters the count into the app.



4\. Both watch the screen: `Variance: 0`.



5\. Secretary taps \*\*Close meeting\*\*. System generates a PDF.



6\. Printer prints two copies; both sign; one goes into the



&#x20;  minutes, one into the cash box.







*\*Key screens\*\*







- `group/meetings/close.html`



- `group/meeting\_sheet.html`







*\*Success measure\*\*







- Treasurer's confidence that the app and the box agree.







---







### 4.3 Rose — Group Member







*\*Context\*\*







- 29 years old, mother of two, one of Alice's group members.



- Uses a basic feature phone; no data plan but can receive SMS.



- Occasionally uses a smartphone at a neighbour's shop.







*\*Goals\*\*







- Know her savings balance without asking Alice.



- Get a reminder when her loan repayment is due.



- At cycle end, understand her share-out.







*\*Journey\*\*







1\. \*\*Weekly SMS\*\* — after each meeting, a short SMS:



&#x20;  "SAV: 45,000. LOAN: 120,000. NEXT: 25/Jan." (Alice has enabled



&#x20;  this feature for the group.)



2\. \*\*Occasional USSD check\*\* — dials `\*256\*100#`. Menu:



&#x20;  1) Balance 2) Mini-statement 3) Loan due 4) Meeting date.



&#x20;  Selects 1. Gets her balances. Cost: a few shillings.



3\. \*\*Loan due reminder\*\* — three days before her loan repayment is



&#x20;  due, she receives an SMS with the amount and the date.



4\. \*\*Share-out day\*\* — at the end of the cycle, the group meets.



&#x20;  Alice generates her share-out sheet. Rose's SMS says:



&#x20;  "CYCLE SHARE-OUT: 278,500 UGX. Collect at meeting."







*\*Key screens\*\*







- USSD menus (Phase 8)



- SMS receipts and reminders (Phase 7)



- `member\_portal/statement.html` (for those with internet)







*\*Success measure\*\*







- Members stop phoning the secretary to ask for balances.







---







## 5. Platform staff personas







### 5.1 Peter — Platform Admin







*\*Context\*\*







- Our operations employee.



- Manages the SaaS: tenants, plans, billing, support.



- Uses a desktop browser.







*\*Goals\*\*







- Onboard new tenants quickly.



- Investigate and resolve support tickets.



- Keep payment integrations healthy.



- Never see tenant data unnecessarily (trust).







*\*Journey — a support ticket\*\*







1\. \*\*11:00\*\* — Ticket: "Members list shows fewer rows than we



&#x20;  expect." From Acme SACCO.



2\. \*\*11:05\*\* — Peter opens the tenant's page in the platform admin



&#x20;  console. Sees tenant health: DB rows, last transaction,



&#x20;  recent errors.



3\. \*\*11:10\*\* — Reads the tenant's audit log for the last hour. No



&#x20;  suspicious activity.



4\. \*\*11:15\*\* — Opens a supervised impersonation session. The tenant



&#x20;  admin has granted consent when raising the ticket. Peter browses



&#x20;  the members list as the tenant admin sees it.



5\. \*\*11:20\*\* — Reproduces the issue: it's a filter that is



&#x20;  incorrectly applied. He doesn't change anything as the tenant;



&#x20;  he notes the bug for engineering.



6\. \*\*11:30\*\* — Exits impersonation. The session is logged:



&#x20;  actor, reason, duration, actions.



7\. \*\*11:45\*\* — Replies to the ticket with an estimated fix time.







*\*Key screens\*\*







- `platform/tenants/list.html`



- `platform/tenants/detail.html` — tenant health



- `platform/impersonation/start.html`



- `platform/support/tickets.html`







*\*Success measure\*\*







- Resolution within SLA without touching tenant data unless needed.



- Every impersonation is logged and justified.







---







### 5.2 Ruth — Regulator (UMRA field officer)







*\*Context\*\*







- Inspects SACCOs periodically.



- Today: reviews a specific SACCO's returns submitted through



&#x20; SACCO MIS.



- Not a user of the app in the current phase; will access



&#x20; submitted returns via a separate reporting portal in Phase 11.







*\*Goals\*\*







- Verify submitted returns quickly.



- Compare current quarter to the last.



- Sample a few transactions to verify reporting.







*\*Journey — inspection prep\*\*







1\. Opens the SACCO's submitted returns (PDFs and XLSX exported by



&#x20;  the SACCO from SACCO MIS).



2\. Uses the management report pack (also exported from SACCO MIS)



&#x20;  to spot-check: total savings, loan book, PAR, provisioning.



3\. Verifies consistency: PAR matches the aging report; provisions



&#x20;  match the balance sheet.







*\*Key screens (SACCO-side)\*\*







- `reports/umra\_return.html` — quarterly return



- `reports/portfolio.html` — PAR and portfolio



- `accounting/balance\_sheet.html`







*\*Success measure\*\*







- The SACCO can hand over a complete return within minutes of



&#x20; request.







---







## 6. Cross-cutting needs







Every persona shares these requirements. They are documented here



because they inform UI decisions across modules.







### 6.1 Speed on poor connectivity







- Pages are server-rendered HTML; under 70 KB gzipped.



- No heavy JavaScript framework.



- Images lazy-loaded.



- Tables paginate at 25 rows.



- Search results stream on type-ahead (HTMX).







### 6.2 Predictable, fast actions







- Deposit: 3 fields, submit, receipt. Under 60 seconds.



- Repayment: 3 fields, submit, receipt. Under 60 seconds.



- Member search: by name, phone, or member number. Under 2 seconds.



- Approval queue: loads in under 2 seconds even at 5,000 members.







### 6.3 Language







- MVP: English and Luganda.



- v1.5: Runyankole, Acholi, Swahili.



- Numbers and dates use Ugandan conventions (UGX, DD/MM/YYYY).







### 6.4 Accessibility







- Touch targets min 44×44 px on mobile.



- Color contrast at WCAG AA.



- Forms usable with one hand.



- No reliance on color alone for status.







### 6.5 Trust and auditability







- Every money movement has a printable receipt.



- Balances shown to members match the ledger to the cent.



- Any correction is via a reversal entry, not an edit.



- Audit log records who did what, when, and from where.







### 6.6 Security







- Privileged roles must use TOTP 2FA (see `docs/08\_security.md` §3.3).



- Sessions expire after 8 hours idle.



- Sensitive fields (NIN) are masked for roles that don't need them.



- Cookies are `Secure`, `HttpOnly`, `SameSite=Lax`.







---







## 7. Anti-personas







People we do not serve, by design:







| Not a persona | Why |



|---|---|



| The consumer end-borrower (individual) | We serve SACCOs, not individuals |



| The MFI loan officer at a Tier-2 MFI | Our accounting is SACCO-specific |



| The bank branch manager | Different regulatory regime |



| The mobile money agent | We integrate with MoMo, we don't run agent networks |



| The insurance salesperson | We may support insurance products, not sell them |







These exclusions sharpen focus. They can be revisited if the market



moves.







---







## 8. Journey-to-feature map







Which features each journey exercises:







| Journey | Features |



|---|---|



| Sarah's Monday morning | Dashboards, loan approvals, PAR, reports |



| James's day | Savings deposit/withdraw, GL posting, cash session |



| David's field day | Loan application, appraisal, repayment, arrears |



| Grace's month-end | Trial balance, P\&L, balance sheet, reconciliation, returns |



| Michael's audit week | Audit log, hash chain verifier, subledger exports |



| Alice's meeting | Meeting conduct, attendance, collections, fines, close |



| Betty's cash count | Meeting close, variance, PDF output |



| Rose's week | USSD, SMS, share-out sheet |



| Peter's ticket | Platform admin, impersonation, audit |







Every Phase 0–6 deliverable maps to at least one journey. If a



feature doesn't, it's not in scope.







---







## 9. References







- `docs/01\_vision\_scope.md` — product vision



- `docs/03\_domain\_glossary.md` — vocabulary



- `docs/08\_security.md` — roles and permissions



- `docs/19\_implementation\_document.md` — module map



- `docs/21\_development\_phases.md` — delivery order



- `docs/18\_blueprint\_conventions.md` — how modules are built



