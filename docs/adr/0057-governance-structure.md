# ADR-0057: Governance Structure Modeling

- **Status:** Accepted (2026-11-13, session 31). Phase 10 CLOSED. Partially implemented — position_permissions table deferred to [53]; D5 soft-flag rules deferred to [55] (blocked on [52]).
- **Deciders:** Architect, Compliance Lead
- **Related:**
  - `docs/adr/0053-moneylender-edition.md` — moneylender governance is deferred to that ADR
  - `docs/adr/0054-retention-jobs.md` — RLS-in-tests discipline inherited by this ADR
  - `docs/adr/0055-egress-monitoring.md` — audit-not-hash-chain precedent applied to governance events
  - `docs/21_development_phases.md` Phase 10 (Pilot) — the deliverable that requires this design
  - Three SACCO byelaws analysed: UNS-SACCO (Registered No. 9020/RCS, Uganda), Mwito (CS/No. 3047, Kenya), Kabale University Staff SACCO (P.23772/BCS, Uganda)

## Context

The three SACCO byelaws each define a governance structure that the
system does not model today. UNS-SACCO and Mwito are both operating
SACCOs; Kabale is a founding document for a Ugandan staff SACCO that
registered in December 2023. Reading them together establishes both
the universal pattern and the variation that a data model must
accommodate.

### Universal pattern

Every SACCO has a **Board of 9 members** and a **Supervisory Committee
of 3 members**, both elected at the General Meeting, both statutory
(Kenya: Cooperative Societies Act Cap 490 and SASRA Sacco Societies
Act 2008; Uganda: Cooperative Societies Act Cap 112 as amended 2020).
The Board's officer structure is uniform: Chairperson, Vice
Chairperson, Treasurer, Secretary, plus ordinary members. Terms vary
by jurisdiction (Kenya 3 years, 1/3 retiring annually; Uganda 4 years,
all eligible for re-election), but the body shape is identical.

The Supervisory Committee exists to check the Board — examine ledgers,
do cash audits, verify securities, report to the General Meeting. It
cannot intervene in administration. In Kenya it also serves as the
appeal committee for suspended members (Mwito 56.1(iv)).

### Variation that the data model must accommodate

Two findings shape the design more than the uniform parts.

**Finding 1 — committees are not always drawn from the Board.**
Mwito (Kenya) draws every committee from the Board: Finance &
Administration (3 board), Education (3 board), Audit (≤3 board),
Credit (3 board, chaired by Board Vice-Chair). UNS-SACCO (Uganda)
requires a Vetting Committee elected by the General Meeting (3 elected
plus the District Commercial Officer as ex-officio), not Board members.
Kabale's Loans Committee has 5 members: Treasurer and Loan Officer
(board), plus 3 ordinary members. Two of the three SACCOs allow
committees that mix board and non-board members. A "committee ⊆
board" model would fail on both Uganda documents.

**Finding 2 — Uganda and Kenya statutory sets differ.** Uganda
requires Board + Supervisory + Vetting (per the Cooperative Societies
(Amendment) Act 2020) as a statutory minimum. Kenya requires Board +
Supervisory + Credit + Audit as statutory (per SASRA regulations) with
Vetting replaced by a "Nominating Committee" that is constituted ad
hoc, not continuously. Education and Finance & Administration are
optional in both. The catalogue must be jurisdiction-aware.

### What the system has today

- **`Role` table** for operational roles (manager, teller,
  loan_officer, etc.), with `User.role_id` a single-role-per-user
  model. No concept of elected positions, terms, or committees.
- **`group_positions`** (Phase 8) tracks elected positions per group
  (chair, secretary, treasurer), with `group_cycles` governing the
  term structure per group. Group edition has a working governance
  model; SACCO edition has none.
- **No segregation of duties** enforced anywhere. A user can be
  assigned any combination of permissions regardless of role.
- **No term-expiry tracking.** A board member elected 3 years ago
  would still have access today; the system has no way to know.
- **No regulatory reporting hooks.** UMRA return generation requires
  manual assembly of the current Board and Supervisory roster.
- **Money lender edition** not started; per ADR-0053, its governance
  is (owner + directors + employees), not cooperative structure.

### Scope decision — reference data, not process

The ADR records governance outcomes (who was appointed to what, when,
for what term) rather than driving the governance process. Elections
have jurisdictional rules — Registrar oversight, appeal to the
Cooperative Tribunal, walkouts if quorum fails, verification by
returning officer — that do not map cleanly to a software workflow.
Trying to run an election in-system would create a shadow process
that SACCOs continue to run outside the software anyway. The system's
job is to know who is who, track term expiry, flag conflicts, and
enforce segregation of duties at the access layer. It is not to
replace the AGM.

This is the same discipline established in prior arcs: egress D1
(log-only, no blocking) and retention D7 (application-log evidence
only) both chose the reversible, non-shadow-process option where a
harder enforcement would have created bypasses. Governance follows
the same pattern.

### Scope boundary

- **Uganda-first.** Uganda SACCO byelaws (UNS-SACCO, Kabale) are the
  reference implementations. Kenya catalogue entries (Credit, Audit)
  present in the catalogue but inactive by default; activation is a
  per-tenant configuration choice, not an implementation decision.
- **Group governance — minimal extension.** Existing `group_positions`
  is sufficient for the Phase 8 use case; extended with optional
  committee membership as an additional position class, not replaced
  with the full governance primitive. Revisit if a customer requires
  Credit Committee-grade separation in groups.
- **Money lender governance — deferred.** Per ADR-0053, moneylender
  governance is (owner + directors + employees), no cooperative
  structure, no committees. Its modelling lands with the money
  lender edition, not here.

## Decision

### D1 — Reference data, not process

The system records governance outcomes; it does not drive elections,
AGM voting, or candidate vetting workflows. Recording covers: who
was appointed, to which body, at what position, for what term, from
what appointment source (elected, co-opted, ex-officio, casual
vacancy), and with what status (active, expired, removed, resigned).
Removal captures a reason from a closed set (term-end, resignation,
removal-by-GM, removal-by-Registrar, death, disqualification,
disciplinary).

Elections, candidate vetting, and AGM resolutions happen outside the
software. The system is told the outcome. This preserves the SACCO's
existing process, avoids shadow workflows, and keeps the software's
regulatory surface honest — the SACCO's official record remains the
GM minutes, not a database row.

### D2 — Universal primitive: (entity, body, position, person, term)

One table, `governance_members`, stores one row per term served. A
person serving two consecutive terms has two rows. A person on both
Board and Supervisory (which should be prevented — see D5) would have
two active rows; the segregation rule flags this as an error.

The tuple is:

```

(entity_type, entity_id, -- SACCO (this ADR), Group (D10 extension), MoneyLender (D11 deferred)
body_code, -- BOARD, SUPERVISORY, VETTING, CREDIT, AUDIT, EDUCATION, FINANCE_ADMIN, custom
position_code, -- CHAIR, VICE_CHAIR, TREASURER, SECRETARY, MEMBER, custom
person_user_id, -- FK to users.id
term_start, -- DATE
term_end, -- DATE, nullable (active term has no end yet)
status, -- ACTIVE, EXPIRED, REMOVED, RESIGNED
appointment_source, -- ELECTED, CO_OPTED, EX_OFFICIO, CASUAL_VACANCY
removed_reason, -- closed set, NULL when active
removed_at) -- TIMESTAMP, NULL when active

```


The row is tenant-scoped (`tenant_id`); RLS applies per ADR-0054
discipline. Board roster is
`WHERE body_code='BOARD' AND status='ACTIVE'`.

### D3 — Position catalogue

Standard codes present in every SACCO:

- `CHAIR` — Chairperson / Chairman
- `VICE_CHAIR` — Vice Chairperson / Vice Chairman
- `TREASURER` — Treasurer
- `SECRETARY` — Secretary / Honorary Secretary / General Secretary
- `MEMBER` — Ordinary committee member

Custom codes extend the standard set per-SACCO. Kabale's
instrument specifies Publicity, Loan Officer, Investment Officer,
Welfare Officer as Board positions beyond the four officers plus
ordinary member. The catalogue is per-tenant; standard codes are
reserved and cannot be shadowed.

Position metadata: `requires_board_membership` (bool, default false;
true for CHAIR, VICE_CHAIR, TREASURER, SECRETARY in both jurisdictions
— a Treasurer must be a Board member), `is_officer` (bool; the
four officers plus custom-officer codes).

### D4 — Body catalogue

Statutory and optional bodies, jurisdiction-aware:

**Uganda statutory** (default for SACCO edition v1):
- `BOARD` (size 9, elected at GM, quorum 5)
- `SUPERVISORY` (size 3, elected at GM, must be independent of Board)
- `VETTING` (size 3 elected + DCO ex-officio, per Cooperative
  Societies (Amendment) Act 2020 §18A)

**Kenya statutory** (inactive by default; enable via tenant config):
- `BOARD` (size 9)
- `SUPERVISORY` (size 3, elected at GM, appeal committee for
  suspended members)
- `CREDIT` (size 3, drawn from Board, chaired by Board Vice-Chair)
- `AUDIT` (≤3, drawn from Board, Board Chair cannot be member)

**Optional in both**:
- `EDUCATION`
- `FINANCE_ADMIN`
- `CUSTOM` (tenant-defined; UNS-SACCO has no such body today but the
  administrative inquest commission — 1 board + 1 supervisory +
  1 member per Article 44 — is a candidate pattern; not modelled
  in v1 since it is ad hoc per case, not continuously constituted)

Body metadata: `min_size`, `max_size`, `quorum_size`, `term_years`,
`requires_tenant_config` (true for Kenya-only bodies — default off).

### D5 — Segregation of duties: enforce the enforceable, flag the rest

**Enforced** (system blocks the assignment, no override):

- Same person cannot be on `BOARD` and `SUPERVISORY` simultaneously.
  Mwito 55.1 ("no member of the board within 2 years preceding ...
  eligible for membership of the supervisory committee") and UNS-SACCO
  Article 40 (independence) both forbid this; it is a structural
  matter, not a matter of judgment.
- Same person cannot be `CHAIR` and `TREASURER`. Both are officer
  positions; the byelaws assume distinct holders. Enforced as a
  cardinality rule on the (body, position) pair when
  `is_officer=true`.
- Same person cannot be both `TREASURER` and `telller` (operational
  role) simultaneously. This is the standard cash-control rule and
  emerges from Mwito 40.1(b) ("establish and approve appropriate
  policies including cash handling") even where the byelaw does not
  state it explicitly — it is the reason for the byelaw's existence.
- A person who is an active Vetting Committee member cannot be an
  active candidate for any elected position during their vetting
  term. UNS-SACCO Article 21(e) ("must conduct themselves in a
  manner that does not conflict with the SACCO's vision, mission,
  policies, procedures, principles and standards") and 21(d)
  ("shall not be out-going members of the committee") imply this;
  enforced because the conflict is direct and unambiguous.

**Flagged** (audit-logged at term start; the SACCO may override with
a reason; the override is itself audit-logged):

- Board member delinquent on SACCO loans (Mwito 35.1(f): "delinquent
  on loans with the SACCO for more than 60 days within 2 years prior
  to elections"). The rule is eligibility, not active-term
  disqualification — a member can become delinquent *after* election
  without losing the seat. Flag at term start if applicable at that
  moment; log ongoing delinquency as a separate operational event
  (not a governance event). The SACCO decides whether to act on it.
- Board member within 2nd-degree blood or marriage relation to a
  SACCO employee (UNS-SACCO Article 34(a)). The system records
  declared relationships; a join on the relation table flags the
  overlap. Not a block, because declaring a relationship requires
  the SACCO to first have a relationship register — which is itself
  a policy decision.
- Chairperson term-limit overrun (Mwito 48.2: "no person shall serve
  as a chairman for more than two consecutive terms and no person
  who has held office for two consecutive terms shall be eligible
  as chairman for a period of three years"). Flag at term start if
  the term-limit rule is violated; the SACCO may override with a
  reason.

The rationale for the enforce/flag split is drawn from prior arcs:
hard blocks on soft conflicts force bypasses (a person's name goes
on a relative's byelaw declaration; a delinquent board member's
loans are "restructured" on paper). Audit-logged flags with an
override reason record the SACCO's decision honestly. Enforced
blocks on structural conflicts (Board-and-Supervisory, Chair-and-
Treasurer) do not force bypasses because there is no legitimate
reason to hold both roles.

**Operating mode (R1):** The four hard-enforce rules above apply in
FULL operating mode. Their enforcement is the target state, not a
current state — they first become enforceable at end of Phase 10.3a
(governance structure implementation). Prior to that, no tenant is
enforced against them; the D5 rules describe what the system will
enforce once the primitive is live.

Two operating modes govern behaviour once the primitive exists:

  - **FULL** — all four structural rules enforced unconditionally.
    The SACCO operates at the governance standard its byelaws and
    regulators assume. Self-approval is never allowed on any
    transaction.

  - **LIMITED** — the four structural rules are suspended, on the
    grounds that a 5-person SACCO cannot staff four distinct officers.
    The critical-path transactions (period close, DSR erasure, member
    PII export) remain dual-controlled in this mode — a lone
    treasurer closing the period or erasing a member's PII is a DPA
    2019 and fraud-control failure regardless of tenant size.

New SACCO tenants provision at LIMITED mode by default — at FULL
with one privileged user, the SACCO bypasses the system on day two
and every control the software claims becomes a lie. The graduation
prompt (ADR-0058 D6) tells the tenant when they can enable FULL.

The transition between modes is dated and audited. LIMITED mode
generates a disclosure in UMRA returns (ADR-0058 D5) — the
regulator sees the tenant's actual control level. Delegated
authority (S.I. 51/2020) is NOT modelled by the operating mode; a
tenant needing it is a follow-up ADR.

The mechanics — threshold values, disclosure format, graduation
trigger, storage — are owned by **ADR-0058** (SoD materiality and
operating mode), which is the source of truth for everything
except the four structural rules stated above.

**D5 enforcement is at the data layer, not the RBAC layer.**
Governance row insert triggers the check; RBAC permission
assignment is separate (see D8).

### D6 — Term tracking and expiry notification

Term length is per-body (`term_years` in the body catalogue). A
weekly Celery task (Sunday 08:00 KLA, `batch` queue) generates a
term-expiry report for all active terms ending within 90 days. The
report surfaces in the dashboard at `/governance` and is emailed to
the current Chairperson and Secretary of the affected body.

Kenya's staggered retirement (Mwito 37.3: "one-third of the board
members shall retire every year") is representable by having
per-term `term_end` differ across Board members elected in
different years. The expiry notification therefore naturally rolls:
one-third of the Board's terms end each year.

Uganda's synchronized expiry (all elected same year, all end same
year) is also representable — same schema, different distribution
of `term_end`.

**Expired terms do not auto-remove operational access.** The system
flags the term as expired; the SACCO's AGM or Board resolves the
next appointment. During the interregnum (after `term_end`, before
the next appointment), the row status is `EXPIRED` and the
operational permissions derived from the role remain active until
the next appointment is recorded (or the SACCO explicitly removes
the person from the operational role). This is deliberate: forcing
permission loss at term expiry would lock the SACCO out of the
system between AGMs if the AGM is delayed, which happens routinely.

### D7 — Regulatory reporting hooks

`governance.roster_snapshot(as_of_date)` returns the SACCO's
signatories as of any date. Used by:

- UMRA return generation (`docs/21_development_phases.md` Phase 9.1
  return forms that require Board/Supervisory listing — usually
  Returns 1 and 8)
- External audit preparation
- Historical re-issue of returns (if a return was filed with the
  wrong signatory set, the correct set can be reconstructed)
- Cooperative Registrar annual return (Mwito 33.1 / UNS-SACCO
  Article 26(16) Form III)

The `as_of_date` parameter is load-bearing: the current roster is
`WHERE status='ACTIVE'`, but the historical roster for a
reissue-request is `WHERE term_start <= as_of AND (term_end IS NULL
OR term_end >= as_of)`. Both queries are supported; a single
function serves both.

### D8 — RBAC integration

Every governance position maps to a permission set via a configurable
`position_permissions` table (per-tenant). Defaults:

| Position | Permissions granted |
|---|---|
| CHAIR | `governance.read`, `governance.approve.*`, full operational read |
| VICE_CHAIR | same as CHAIR, minus board-level approvals that require CHAIR signature |
| TREASURER | `governance.read`, cash operations read, financial approval (`approvals.financial.*`) |
| SECRETARY | `governance.read`, minutes + correspondence management |
| MEMBER | `governance.read` |
| SUPERVISORY member | `audit.read`, `audit.inspect`, full operational read (read-only on operational write) |
| VETTING member | `vetting.read`, `vetting.write` (candidate list + vetting outcomes) |
| CREDIT member (Kenya) | `loans.approve.*` at configured threshold |

Segregation rules from D5 are enforced at permission-assignment
time. Attempting to assign `TREASURER` to a user who already has
`teller` permission raises `SegregationViolation` and aborts.

### D9 — SACCO-specific scope: Uganda first

The initial implementation enables the Uganda statutory set only:

- BOARD (9 members)
- SUPERVISORY (3 members)
- VETTING (3 elected + ex-officio)

Optional Uganda bodies (Education, Finance & Administration) present
in the catalogue but not enabled by default. Advisory committees
that are not standard in Uganda byelaws (e.g., if a specific SACCO
has an Audit Committee) can be enabled per-tenant via the CUSTOM
body type.

Kenya statutory bodies (Credit, Audit) present in the catalogue but
`requires_tenant_config=true`. Enabling them is a per-tenant choice
when a Kenyan SACCO joins the pilot. No code change required.

### D10 — Group governance: minimal extension

Group edition already has `group_positions` (Phase 8). This ADR does
not replace it. Two extensions:

1. **Optional committee membership as an additional position
   class.** A group can designate a member as `CREDIT_COMMITTEE`
   or `LOAN_COMMITTEE` beyond the existing chair/secretary/treasurer
   positions. This is a `position_code` extension to the existing
   enum, not a new table.

2. **Optional SoD flag.** The `teller`-cannot-be-`treasurer` rule
   (D5) is group-relevant and can be enabled per-group. Default
   off; groups with cash handling enable it.

Full committee primitive (multiple bodies per group, mixed
membership, per-body quorum) is deferred. Revisit if a group
customer requires Credit Committee-grade separation with mixed
membership.

### D11 — Money lender governance: explicit v1 deferral

The moneylender edition has a structurally different governance
shape: owner (individual or corporate), directors (if corporate),
and employees. No cooperative bodies, no General Meeting, no
Supervisory Committee.

ADR-0053 R1 D16 resolves this ADR's original deferral. The
moneylender governance model is explicitly out of scope for v1:
tenant admins + `User.role_id` cover the operational need. If a
real moneylender pilot tenant requires director tracking (a
corporate lender with a board, versus a sole trader), that becomes
ADR-0053 R2 — a small, self-contained model. It does NOT retrofit
this ADR's cooperative primitive onto a non-cooperative entity;
the two governance shapes are structurally different, and combining
them would obscure both.

ADR-0057's `governance_members` table is not used for moneylenders.
Revisit criterion recorded in ADR-0053 R1 D16.
### D12 — Storage

Three new tables:

- **`governance_members`** — the primitive from D2
- **`position_catalogue`** — position codes + metadata (D3)
- **`body_catalogue`** — body codes + jurisdiction tags + metadata (D4)

All three tenant-scoped; RLS applied per ADR-0054 discipline (which
means `TENANT_TABLES` + `_WIPE_ORDER` updates in `app/conftest.py`,
observed at each tenant-scoped table's first appearance — this is
the fourth occurrence of that pattern in the codebase, expected per
`docs/23_handoff.md` §8 trap log).

Migration `0061_governance_structure.py`:

```sql
CREATE TABLE position_catalogue (
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    code VARCHAR(40) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    requires_board_membership BOOLEAN NOT NULL DEFAULT FALSE,
    is_officer BOOLEAN NOT NULL DEFAULT FALSE,
    is_standard BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (tenant_id, code)
);

CREATE TABLE body_catalogue (
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    code VARCHAR(40) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    min_size INTEGER NOT NULL,
    max_size INTEGER NOT NULL,
    quorum_size INTEGER NOT NULL,
    term_years INTEGER NOT NULL,
    requires_tenant_config BOOLEAN NOT NULL DEFAULT FALSE,
    jurisdiction VARCHAR(20),
    PRIMARY KEY (tenant_id, code)
);

CREATE TABLE governance_members (
    id BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    body_code VARCHAR(40) NOT NULL,
    position_code VARCHAR(40) NOT NULL,
    person_user_id BIGINT NOT NULL,
    term_start DATE NOT NULL,
    term_end DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    appointment_source VARCHAR(20) NOT NULL,
    removed_reason VARCHAR(40),
    removed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

Indexes: (tenant_id, body_code, status),
(tenant_id, person_user_id, status) for SoD checks,
(tenant_id, term_end) for expiry scan,
partial unique (tenant_id, body_code, person_user_id) WHERE
status='ACTIVE' — prevents multiple simultaneous active terms
on the same body. Legitimate data never needs it: one person
holds a seat or does not.

Foreign keys on body_code / position_code are enforced at the
application layer (composite FK into the tenant-scoped catalogues),
not at the schema layer — a composite (tenant_id, code) FK would
require REFERENCES position_catalogue(tenant_id, code) which
Postgres supports, but the auto-generated name would collide across
the two catalogues. Simpler to enforce in application and audit-log
the violation.

person_user_id FK is REFERENCES users(id) ON DELETE RESTRICT
— a governance record must survive; a user cannot be deleted while
they hold an active term.
```

### D13 — Migration strategy: coexist with group_positions

group_positions continues to serve Phase 8 group edition without
change. Adoption of the new primitive in groups is:

- Phase 8 code paths stay as they are

- Phase 10 SACCO implementation uses governance_members exclusively

- Phase 11 hardening (post-pilot) migrates group_positions data
  into governance_members if the group edition benefits; a
  separate migration handles it

No mid-arc table replacement. The two coexist cleanly because they
serve different entity types (group vs SACCO). If a group wants the
SACCO primitive, that is an explicit migrate, not a default.
### D14 — UI surface

- /governance — Board roster view (current members, positions,
  terms). Permission: governance.read.

- /governance/expiry — Term expiry report (90-day window).
  Permission: governance.read.

- /governance/conflicts — Flagged SoD violations (from D5).
  Each flag has a dismiss-with-reason button
  (permission: governance.override_sod; audit-logged).

- /governance/history — Full governance event history
  (appointments, removals, expiries, overrides). Permission:
  governance.read; supports as_of_date filter for D7 snapshots.

- /governance/manage — Appointment and removal forms.
  Permission: governance.manage.

- /admin/governance-catalogue — Per-tenant catalogue
  management (add custom bodies, positions). Permission:
  governance.admin.

Four new permissions in the RBAC catalogue:
governance.read, governance.manage, governance.admin,
governance.override_sod.
### D15 — Audit integration

Every appointment, removal, expiry, and SoD override writes to the
existing hash-chained audit_log (see docs/08_security.md §8.1).

The governance_members row itself is not hash-chained — same
rationale as ADR-0055 D4 for egress_events: routine operational
state belongs in an operational table; the audit chain stays
focused on high-volume, hash-chaining every row would degrade the
daily chain verifier.

Audit events emitted:

- governance.appointed — new active term

- governance.removed — term ended before term_end (resignation,
  removal-by-GM, removal-by-Registrar, death, disqualification,
  disciplinary)

- governance.expired — term passed term_end (system event,
  triggered by the weekly scan, not by a human action)

- governance.sod_overridden — SACCO dismissed a flagged conflict

Historical re-issue (D7) reads from audit_log +
governance_members, so the audit chain remains the source of
truth for what was recorded when. Current-state queries read
governance_members directly for performance.
### D16 — Small-SACCO operating mode

A newly registered SACCO of 5–15 members cannot staff the four
structural segregation rules in D5. The rules assume four distinct
humans are available (Board, Supervisory, Treasurer, teller); a
SACCO where the treasurer is also the teller cannot onboard if the
system hard-blocks the overlap.

The system accommodates this with an explicit operating mode — not
a wildcard over-grant. A tenant may declare LIMITED mode:

  - ADR-0057 D5 structural rules are suspended
  - The three critical-path transactions (period close, DSR erasure,
    member PII export) remain dual-controlled
  - The operating mode is disclosed on the dashboard and in UMRA
    returns
  - The tenant is prompted to graduate to FULL mode when staffing
    permits

The mechanics — threshold values, disclosure format, graduation
trigger, storage — are owned by **ADR-0058** (SoD materiality and
operating mode), not this ADR. This ADR records the deferral so
the design contract is explicit: the governance primitive is
reference-data only and acknowledges small-tenant reality without
encoding it here.

**Rejected:** extending the group edition's `group_chair` wildcard
pattern to SACCO. The wildcard is itself a Phase 6–9 debt item
(rbac.py:137-138) that has been re-flagged four times without
resolution. Adopting it for SACCO would multiply the failure
rather than fix it.

**Revisit:** if a real tenant requires delegated authority (chair
delegates to manager for a defined period, per S.I. 51/2020) that
is a separate concern from operating mode and warrants its own ADR.
If a group-edition customer requires operating-mode semantics,
ADR-0058 R2 should scope the group extension; this ADR does not.

## Alternatives considered
### A1 — Model governance as process (drive elections, AGM voting, candidate vetting)

Drive the full election workflow — nominations, candidate vetting
scores, quorum checks, secret ballot recording, appeal to the
Supervisory Committee — inside the application.

**Rejected.** Three reasons: (a) jurisdictional rules differ by
country and by SACCO-specific byelaw, and the software cannot know
which applies; (b) quorum walkouts, postponement, and re-scheduling
are routine events that a workflow engine cannot represent without
a shadow-process that diverges from the actual AGM minutes; (c) the
Registrar (Kenya and Uganda) is the authority; if the software's
election record disagrees with the Registrar's approved minutes,
the Registrar wins. A shadow-process creates a second source of
truth that is guaranteed to diverge.

Recording the outcome — who was appointed — is honest. The General
Meeting's minutes remain the authoritative record.
### A2 — Skip committees; model only Board and Supervisory

Model only the two bodies every SACCO has, and represent committees
as free-text notes on the Board member's profile.

**Rejected.** Uganda statutory requires a Vetting Committee (per
Cooperative Societies (Amendment) Act 2020 §18A); skipping it would
fail regulatory inspection. Kabale and UNS-SACCO both have Loans
Committees that approve loans within the SACCO's internal
delegation; a Loans Committee that is not modelled cannot be
integrated with the loan approval workflow (the existing
maker-checker pattern). Skipping committees postpones the modelling
to a later ADR and leaves Phase 10 pilot unable to serve the SACCOs
in scope.
### A3 — Hard-block all segregation-of-duties conflicts

Enforce every conflict — including soft ones — as a hard block. A
board member who becomes delinquent on a loan is blocked from
access; a board member related to a staff member is blocked from
appointment.

**Rejected.** The prior arcs establish the pattern: egress D1
(log-only), retention D7 (application-log evidence only). Hard
blocks on soft conflicts force bypasses — a SACCO facing a
term-ending board member who still has 20 days of a loan payment
outstanding would either suspend them administratively (disrupting
their term) or "restructure" the loan on paper (falsifying the
state). Audit-logged flags with an override reason record the
SACCO's decision honestly. The system's role is to surface the
conflict; the SACCO's role is to act.

Structural conflicts (Chair-and-Treasurer, Board-and-Supervisory)
are enforced because there is no legitimate reason to hold both
roles; enforced blocks there do not force bypasses.
### A4 — Separate ADR per entity type

Write ADR-0057 for SACCO, ADR-00XX for group edition extension,
ADR-00YY for moneylender, each with its own primitive.

**Rejected.** The three share the same primitive shape
(entity, body, position, person, term) with different body
catalogues and different enforcement lists. A single ADR with per-
entity decisions (D9 SACCO, D10 group, D11 moneylender) keeps the
shared primitive visible and the variations explicit. Three ADRs
would repeat the primitive three times and risk drift.
### A5 — Migrate group_positions to governance_members immediately

Phase 8's group_positions is replaced with governance_members
in the same migration; no coexistence.

**Rejected.** Phase 8 group tests are green; a mid-arc table
replacement would break existing tests, require test rewrites, and
introduce regression risk into a working component. The arc
discipline from prior arcs (retention, egress) is clear: do not
replace working components when coexistence is a valid alternative.
Migrate in Phase 11 if and when the group edition benefits.
### A6 — Store governance as JSON in tenants.settings

Store the board roster as a JSON blob in the existing
tenants.settings column.

**Rejected.** Four specific failures: (a) no RLS on the JSON blob
— anyone with tenant access sees the full blob regardless of
governance-read permission; (b) no audit granularity — a single
blob update does not record "Chairperson X removed, Chairperson Y
appointed" as distinct events; (c) no query surface for UMRA
returns or regulatory reporting — roster_snapshot(as_of_date)
would require loading every historical settings revision; (d) no
per-term history — JSON overwrites lose the prior term, which
defeats D7's historical re-issue use case.
### A7 — Store governance events only in audit_log, no operational table

Skip governance_members; derive the current roster from
audit_log by replaying appointment and removal events.

**Rejected.** Same class of concern as ADR-0055 D4: the audit
chain stays focused on high-volume operational events; using it
as the primary query surface for "who is on the board today"
would require every governance query to replay the chain, which
scales poorly. The two-table pattern (operational state +
audit chain) is the established pattern from egress and from
member_pii_escrow. Keep it consistent.
## Implementation snapshot

To be filled at Phase 10 close — expected to include:

- Files created: app/core/governance/{__init__,models,catalogue,service,permissions}.py,
  migrations/versions/0061_governance_structure.py,
  app/tenants/governance/routes.py,
  tests across tests/unit/governance/ and
  tests/integration/test_governance_*.py

- Files modified: app/__init__.py (_import_models() registers
  the module), app/conftest.py (TENANT_TABLES, _WIPE_ORDER
  — the fourth occurrence of this pattern; documented in §8),
  app/core/security/rbac.py (four new permissions),
  app/tasks/__init__.py (term-expiry weekly task)

- Test count: TBD (estimate ~40–60 new tests based on surface —
  3 tables, 1 service, 6 UI routes, permission enforcement,
  SoD rules, term expiry scan)

- Migration head at commit: 0061_governance_structure

- Full suite result recorded at commit time

## Revision log

R0 — 2026-11-04 — initial draft.

Zero revisions at Phase-10-open. Retention closed with R0 only;
egress closed with R1 + R2. If governance ends R0, the ADR was
correct from drafting — a reasonable expectation given the analysis
is based on three complete byelaws rather than forward-looking
design.
R1 — 2026-11-05 — Phase 10 reading-and-scoping session. Six
corrections, verified against HEAD 814c664:

  C1. D12 migration `0061_governance_structure.py` is accurate —
      no renumber needed. 0060 is consumed by egress_events (ADR-0055
      migration), per conftest.py:194. Phase 10 head is 0061.

  C2. D11 reworded: the circular deferral between ADR-0057 D11
      ("deferred to ADR-0053") and ADR-0053 (no such section) is
      closed by ADR-0053 R1 D16. D11 now points at that resolution
      explicitly, not at ADR-0053 as a black box.

  C3. Consequences "third occurrence of TENANT_TABLES update" is
      factually the fourth at HEAD (Phase 8 group = 1st, DSR/anomaly
      = 2nd, member_otp = interstitial, egress = 3rd, governance =
      4th). Wording corrected to "fourth occurrence."

  C4. D12 gains a partial unique index on governance_members:
      (tenant_id, body_code, person_user_id) WHERE status='ACTIVE'.
      Prevents the "multiple simultaneous active terms on the same
      body" state flagged in the revisit criteria. Legitimate data
      never needs it — one person holds a seat or does not.

  C5. D5 gains an operating-mode prefix. The four structural rules
      (Board≠Supervisory, Chair≠Treasurer, Treasurer≠teller,
      Vetting≠candidate) are the target state, not the current
      state — they first become enforceable at end of 10.3a.
      LIMITED mode (per ADR-0058) suspends them subject to
      critical-path enforcement; FULL mode enforces unconditionally.

  C6. New D16 — Small-SACCO operating mode. Points at ADR-0058
      for mechanics; records the deferral from this ADR so the design
      contract is explicit.

Sections not listed above are unchanged.

R2 — 2026-11-05 — Execution reordering. Phase 10.1 (collateral
register) opened before 10.3a (governance). Actual migration sequence:
  0061_loan_collaterals  (Phase 10.1, commits first)
  0062_governance_structure  (Phase 10.3a)
R1's C1 claimed governance at 0061; corrected by execution reality.
Consequences and other sections unaffected.

R3 — 2026-11-06 — ADR accepted. Phase 10.3a shipped across three
sessions (2026-11-05 to 2026-11-06). Migration 0064 renamed from
0064_governance_termination_signal (33 chars) to
0064_governance_term_signal (27 chars) to fit alembic_version
VARCHAR(32); the initial 0062-0064 sequence applied cleanly on dev
after the rename. Implementation diverges from the ADR snapshot in
five specific ways, each recorded as debt at 10.3a close:

  W1. Model location: app/tenants/governance/ (codebase convention)
      not app/core/governance/ (this ADR's Implementation snapshot).
      All three tables are tenant-scoped, matching loan_collaterals
      (Phase 10.1) and every other tenant-scoped module. Same class
      of divergence as ADR-0053 debt [43].

  W2. D2 vs D12 shape: D2 spec'd a universal tuple with
      entity_type/entity_id; D12's inline SQL simplified it to
      tenant_id only. Resolved toward D2 -- migration 0063 adds
      entity_type (default 'SACCO') and entity_id (backfilled from
      tenant_id). v1 enforces entity_type='SACCO' at the service
      layer; GROUP and MONEYLENDER values are reserved. Phase 11's
      eventual group migration (D13) becomes data-only, not
      schema-plus-data.

  W3. D8 position_permissions table deferred: v1 hardcodes role
      defaults in rbac.py. D8's "configurable per-tenant map" needs
      a 4th table (beyond D12's three). Deferred (debt [53]).

  W4. D5 rule 4 (Vetting!=candidate) reworded to defer. v1 has no
      candidate concept (elections run outside the system per D1).
      Three of four structural rules enforce in FULL mode; the
      fourth is a documented no-op until D1 is revisited (debt [54]).

  W5. Semantic audit events (D15's governance.appointed/.removed/
      .expired/.sod_overridden) deferred: audit_log has no
      event_code column. governance_members row carries its own
      history (term_start, status, removed_at) sufficient for
      user-facing /governance/history. Debt [52].

D5's operating-mode rules: v1 ships _operating_mode() as a stub
returning 'LIMITED' unconditionally. FULL-mode enforcement is wired
into _check_sod but unreachable in v1. Phase 10.3b (ADR-0058)
replaces the stub.

D14's 6-route UI estimate ships as 8 (adds appointment GET+POST --
D2 requires recording who was appointed and there is no other path).

Status remains Accepted.

## Revisit criteria

- Pilot SACCO requires a body not in the catalogue. Add body
  code; no ADR revision. Custom body type (D4) is the mechanism.

- Kenya SACCO joins the pilot. Enable Kenya statutory bodies
  via tenant config; no ADR revision. D4 already supports.

- Regulator requires governance changes to be hash-chained.
  Revisit D15; add Merkle root per term-period to audit_log.

- Group edition requires committee-level approval workflow with
  mixed membership. Revisit D10; scope a group-specific ADR.

- Moneylender edition implementation surfaces governance
  requirement not covered by ADR-0053. Cross-reference; may need
  R1 note on ADR-0057 or a follow-up ADR. D11 defers to ADR-0053;
  if ADR-0053's model proves insufficient, ADR-0057 is not the
  right place to solve it.

- Vetting Committee moves to in-system candidate vetting. If
  the SACCOs demand it and jurisdictional rules are stable enough
  to encode, revisit D1 (currently reference-data only). The
  default remains: elections outside the system.

- Board size changes. UNS-SACCO and Mwito both specify 9; if a
  SACCO byelaw allows 7 or 11, that is a body_catalogue.max_size
  per-tenant config, not an ADR revision.

- Multiple simultaneous active terms for one person on the same
  body. The data model permits this if the term-start rows are
  not enforced; the enforced-SoD check in D5 does not currently
  prevent it. If observed in practice, add a check constraint
  (tenant_id, body_code, person_user_id, status='ACTIVE') unique.

## Consequences

Positive:

- SACCO edition closes a modelling gap. Board, Supervisory,
  and Vetting bodies are represented for the first time. UMRA
  return generation can query the current roster without manual
  assembly; historical re-issue becomes a data query, not an
  archive dig.

- Segregation of duties enforced at the access layer. The
  Treasurer-cannot-be-Teller rule (and Chair-cannot-be-Treasurer,
  and Board-cannot-be-Supervisory) closes a class of fraud risk
  that the current system does not address. No SACCO byelaw
  explicitly requires the system to enforce these; every byelaw
  assumes them, which is why the enforce list is chosen where
  bypass is illegitimate.

- Term expiry is tracked. Board and Supervisory terms
  currently roll over silently in the system; after this ADR they
  generate a 90-day report. AGMs can be planned around expiry;
  interregnum is visible.

- Group edition extension is minimal. Two small additions to
  group_positions (position code extension, SoD flag) deliver
  the group-relevant governance benefit without a table migration.
  Phase 8 stays untouched, phase 10 is not blocked.

- Moneylender scope boundary explicit. ADR-0053 owns the
  moneylender governance model; ADR-0057 does not silently include
  it. Cross-ADR boundary is recorded so future implementation
  does not accidentally widen either.

Negative / accepted:

- Elections, AGM voting, candidate vetting are outside the
  system. The SACCO continues to run these processes with its
  existing tools; the system is told the outcome. Accepted: an
  in-system process would create a shadow source of truth that
  diverges from the Registrar's approved minutes. Reference data
  is honest; process-driving is theatre.

- Expired terms do not auto-remove access. During an AGM
  interregnum, a board member whose term has expired still holds
  operational permissions until the next appointment is recorded
  or the SACCO removes the role. Accepted: forcing permission
  loss at term expiry would lock the SACCO out of the system
  between AGMs, which occur irregularly. The expiry report (D6)
  surfaces the state; the SACCO acts.

- Soft SoD conflicts are flaggable, not enforced. A board
  member related to a staff member can be appointed; the system
  flags it, the SACCO overrides with a recorded reason. Accepted:
  hard blocks force bypasses; audit-logged flags record the
  SACCO's decision.

- Kenya statutory bodies inactive by default. A Kenyan SACCO
  joining the pilot needs a one-time catalogue configuration to
  enable Credit and Audit bodies. Accepted: Uganda-first matches
  current pilot SACCOs (UNS-SACCO, Kabale are both Ugandan);
  Kenya activation is a config change, not a code change.

- Group edition stays on group_positions. Full group
  governance (mixed-membership committees, per-body quorum) is
  not modelled; the position-level model remains. Accepted:
  Phase 8 use case is served by the existing model; group
  committee modelling is deferred to a future ADR if a customer
  requires it.

- Money lender governance not covered. A moneylender joining
  the system (Phase 10) needs a governance model from ADR-0053,
  not ADR-0057. Accepted: the two entity types have different
  governance shapes; combining them into one ADR would obscure
  both.

- Governance events hash-chained only via audit_log. The
  operational governance_members table is not hash-chained.
  Accepted: same class of concern as ADR-0055 D4; the audit
  chain remains the source of truth for what was recorded when;
  the operational table is a performance cache.

- Fourth occurrence of TENANT_TABLES / _WIPE_ORDER update.
  Adding three tenant-scoped tables requires the corresponding
  app/conftest.py updates. Observed three times before (Phase 8 group
  tables, DSR/anomaly tables, egress_events); the pattern
  continues. Accepted: recording it in §8 trap log during Phase
  10 close makes the next occurrence cheaper still.
