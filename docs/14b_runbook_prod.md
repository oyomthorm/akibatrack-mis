# Runbook — Production

Production operations procedures. Sections 2+ (deploy, backups,
RDS access, K8s operations) land in Phase 11. Section 1 (breach
notification) landed in Phase 9.2a as a DPA 2019 §33 obligation.

---

## 1. Incident response — breach notification

This section covers the DPA 2019 §33 breach-response procedure.
Dev-environment procedures live in `docs/14_runbook.md`. This
section is used during an actual incident; the role named as DPO
is the single point of contact for external notification.

### 1.1 What qualifies as a personal data breach

Four categories per DPA 2019 §4:

- **Unauthorized access**: someone reads data they shouldn't.
- **Unauthorized alteration**: data changed without authorization.
- **Unauthorized disclosure**: data leaked, published, or sent to wrong party.
- **Loss or destruction**: data unavailable, unrecoverable.

Distinguish from incidents that are NOT breaches:

- Availability outage with no exposure (e.g. Postgres restart).
- Security alert without confirmed exposure (e.g. failed login burst).
- Internal near-miss with no data actually exposed.

The triage step (1.3) makes the classification. When in doubt,
classify as breach — over-notification is fine; under-notification
is a DPA violation.

### 1.2 Detection sources

Where a breach signal comes from, mapped to existing system surfaces:

| Source | Signal | System | Reference |
|---|---|---|---|
| Anomaly alerts | P1/P2 anomaly fired | anomaly_alerts table | ADR-0052 |
| Egress anomalies | egress.* P1 rules | egress_events + alerts | ADR-0055 |
| Audit chain break | Daily verifier fails | audit_log hash chain | T13 |
| SBOM/image verify failure | Signature or attestation invalid | release verification | ADR-0056 |
| User report | Data subject, tenant, or staff reports exposure | manual triage | -- |
| Third-party notification | Provider reports compromise | manual triage | -- |
| Backup/dump exposure | Bucket misconfigured, dump found | manual triage | T12 |

Each source is prescriptive, not speculative — the runbook points
at what the codebase already produces.
### 1.3 Triage

The DPO (or delegate on-call) opens a breach record within 1 hour
of the signal. Triage answers three questions:

1. **Is this a breach?** -- apply §1.1 criteria; document reasoning.
2. **Severity tier** -- one of three:
   - **Tier 1 (severe)**: PII or financial data exposed; multi-tenant
     scope; >100 data subjects; or evidence of active exfiltration.
   - **Tier 2 (moderate)**: PII exposed but limited to one tenant;
     or non-PII but security-sensitive (credentials); or <100 subjects.
   - **Tier 3 (minor)**: no PII exposed; internal-only incident;
     or attempted-but-failed access.
3. **Scope** -- data classes affected (per §08 §6.1), tenants
   affected, approximate number of subjects.

The triage decision determines the notification path (§1.6).

### 1.4 Containment

Immediate steps mapped to existing system operations:

- **Revoke sessions**: clear Redis session store for affected
  users; force re-authentication.
- **Disable users**: `User.active = False` for compromised accounts;
  invalidate tokens (`token_version` bump).
- **Block egress host**: add host to deny list, or trigger
  wrapper's fail-hard path via rule threshold.
- **Rotate secrets**: `SECRET_KEY`, `JWT_SECRET_KEY`,
  `ENCRYPTION_KEY`, provider credentials (per §08 §6.4).
- **Isolate tenant**: `Tenant.status = 'suspended'` if the breach
  is tenant-scoped and ongoing.
- **Snapshot state**: pause DB read-replica; freeze `audit_log`
  (stop the daily chain verifier) so chain state is preserved
  for evidence.

Containment steps must NOT destroy evidence -- the post-containment
state is what feeds §1.5 preservation.
### 1.5 Evidence preservation

Before remediation destroys state:

1. **Audit log snapshot**: query `audit_log` for the affected
   window and tenants; export as JSON with chain-hash proof.
2. **Egress events dump**: `egress_events` for the window; export
   as JSON. Reference (not expose) the SBOM of the running image.
3. **Application logs**: relevant Celery task logs, Flask request
   logs; retain for the incident record.
4. **SBOM and image digest**: digest of the running image at time
   of incident, plus SBOM from `sbom/<tag>.cdx.json` (ADR-0056).
5. **Chain verification proof**: run `verify_global_chain()` and
   capture output — proves audit trail was intact up to the incident.

Preservation is read-only; no purge jobs (ADR-0054) should run
against the affected tenant during the incident window.

### 1.6 Notification decision and timing

The 72-hour clock starts when the DPO becomes aware of a breach
(DPA 2019 §33(1)). "Awareness" is when triage (§1.3) classifies
the event as a breach — not when the signal first appears.

| Tier | Notify PDPO | Notify subjects | Time to PDPO |
|---|---|---|---|
| Tier 1 | Yes | Yes | Within 72 hours |
| Tier 2 | Yes | If high risk to subjects | Within 72 hours |
| Tier 3 | No (record only) | No | -- (log in register) |

If the 72-hour window expires without a complete notification,
DPA 2019 §33(4) permits **initial notification followed by
supplementary notification** — the initial must include why full
information is unavailable and when it will be provided.
### 1.7 PDPO notification

**Channel**: Personal Data Protection Office, National Information
Technology Authority - Uganda (NITA-U). Written notification;
email address in the contacts registry (§1.9).

**Required content** (DPA 2019 §33(3)):

1. Nature of the breach: categories of data, approximate number
   of subjects.
2. Contact details of the DPO.
3. Likely consequences of the breach.
4. Measures taken or proposed to address the breach and mitigate
   adverse effects.

**Template** (Appendix A): five-paragraph skeleton that maps to the
four required content items plus one paragraph for supplementary
notification if applicable.

#### Appendix A — PDPO notification template

> To: [PDPO email]
> Subject: Personal Data Breach Notification — [Organisation] —
> [Date] — Ref [Breach ID]
>
> 1. **Nature of the breach.** On [date] at [time] UTC, we
>    detected [describe: unauthorized access / disclosure /
>    alteration / loss]. The affected categories of personal data
>    were [list, per §08 §6.1 classification]. Approximately [N]
>    data subjects across [M] tenants are affected.
>
> 2. **Contact details.** Data Protection Officer, [Name],
>    [Email], [Phone], [Postal address].
>
> 3. **Likely consequences.** [Describe likely harm: identity
>    theft, financial loss, distress, exposure of sensitive
>    categories; per triage findings].
>
> 4. **Measures taken.** Containment: [list]. Remediation:
>    [list with commit references]. Mitigation for affected
>    subjects: [describe measures communicated].
>
> 5. **Follow-up.** [If supplementing: reference prior
>    notification timestamp and provide previously missing
>    information.]
### 1.8 Data subject notification

When required (Tier 1 always; Tier 2 if high risk to subjects),
notify in clear, plain language:

1. Nature of the breach.
2. Contact details of the DPO.
3. Likely consequences.
4. Measures taken or proposed.
5. Advice on steps subjects can take (e.g. change password,
   monitor statements).

**Channel**: existing member communication channels per tenant
(SMS via ADR-0049 for scale; email for staff tenants). Language:
English per SACCO byelaws; translation if the affected tenant's
membership base warrants.

**Not** via the channel that was itself compromised — if the SMS
pipeline is the breach vector, use email; if email is the vector,
use postal or portal-based notification.

### 1.9 Roles and contact registry

**Roles** (single point of contact for external notification):

- **Data Protection Officer (DPO)** — named individual; primary
  point of PDPO contact. Only role that can authorize PDPO
  notification.
- **Security Lead** — technical lead for containment and
  evidence preservation.
- **Incident Commander** — one person coordinates the incident
  end-to-end; may be DPO or Security Lead depending on scope.
- **On-call engineer** — first responder; opens the incident
  record; does not need to be DPO or Security Lead.

**Contact registry**: updated as a routine maintenance action;
on-call rotation maintained there. Placeholder for initial commit:

- DPO: _to be named at pilot_
- Security Lead: _to be named at pilot_
- On-call rotation: _to be established at pilot_

### 1.10 Post-incident

Within 30 days of closure:

1. **Root-cause analysis** — what failed, why, whether the
   threat model predicted it (T-number).
2. **Remediation tracking** — fixes committed; ADRs amended if a
   threat-model response changes.
3. **Lessons learned** — what the runbook missed; update §1
   with a revision log entry.
4. **Follow-up notification** — if supplementary PDPO
   notification was promised at 72-hour mark, deliver on schedule.
5. **Public postmortem** — required by §08 §9.5 ("Publish a
   postmortem within 30 days"); language and audience vary by
   severity.
### 1.11 Record keeping

Every breach — notifiable or not — is recorded in a **breach
register**. Recommended shape: a single file
`docs/incidents/README.md` for the register, one file per incident
entry (`docs/incidents/YYYY-MM-DD-<breach-id>.md`). A table can be
introduced if volume warrants it.

The register has, at minimum:

- Breach ID (sequential).
- Date/time detected.
- Date/time triaged.
- Tier.
- Data classes affected.
- Tenants affected.
- Subject count (approximate).
- Notification decision (PDPO Y/N; subjects Y/N).
- Notification delivery timestamps.
- Root cause.
- Remediation reference (commit hash, ADR update).
- Closed date.

The register is itself regulated evidence — DPA 2019 §33(5)
requires records of all breaches including those not notified.
Retention: **5 years minimum** (aligns with audit-log retention
per ADR-0054 §6.5 floor classes).

### 1.12 Dry-run requirement

Per Phase 9.2b exit criterion ("Runbook dry-run completed"),
this procedure is exercised end-to-end at least annually and
before any major version release. The dry-run:

1. Uses a synthetic incident scenario (not a real breach).
2. Runs through §1.2 → §1.10 with a tabletop or simulated
   technical steps.
3. Exercises the PDPO notification template (§1.7) with a draft
   written, not sent.
4. Exercises the subject notification template (§1.8).
5. Produces an after-action report committed to `docs/incidents/`.

First dry-run: Phase 9.2b (after pen-test procurement unblocks).

### 1.13 Revision log

R0 — 2026-11-04 — initial draft (Phase 9.2a item 9).
