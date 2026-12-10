# Incident Log

This directory holds one file per production incident (breach, data loss, outage, or security event requiring after-action review). Files are created by the incident responder at close, following the procedure in `docs/14b_runbook_prod.md` §1.

## Naming convention

`YYYY-MM-DD-<breach-id>.md`

Examples: `2026-11-05-ransomware-suspected.md`, `2026-12-12-unauthorised-access-portal.md`.

`<breach-id>` is a short slug identifying the incident; it must be unique within the directory. The date is the incident's discovery date, not the close date.

## Content

Each file follows the runbook's after-action template: incident summary, timeline, affected systems and data categories, containment actions, root cause, remediation, and lessons. Redact personal data unless it is essential to the record; the audit log retains identifiers where needed.

## Retention

Incident files are retained for 7 years (aligned with the DPA 2019 breach-notification record-keeping requirement). Files are never deleted; superseded incident reports are moved to `archive/` under the same directory.