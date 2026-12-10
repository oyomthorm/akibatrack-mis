# Tenants — Audit

Read-only viewer for the tenant's audit log.

## Models
- `AuditLog` — the hash-chained, append-only audit trail. Written
  automatically by `app/core/security/audit.py` for every INSERT,
  UPDATE, and DELETE on a sensitive table.

## Services
- `audit_service` — filterable list queries, distinct entity names,
  and hash-chain verification for a tenant's slice.

## Routes (prefix `/audit`)
- `GET /` — paginated, filterable list.
- `GET /<id>` — detail view with before/after diff.
- `GET /verify` — hash-chain verification for a period.

All routes are read-only. There are no write routes; the audit log
is written by the SQLAlchemy listener, never by the UI.

## Events
- Publishes: none.
- Subscribes: none.

## Permissions
- `audit.read` — view the list and detail.
- `audit.verify` — run the hash-chain verification.

## Notes
The audit chain is **global**, not per-tenant. This viewer shows
only the current tenant's rows (RLS enforces that). Verification
therefore checks internal consistency within contiguous runs of
the tenant's own rows. For full global verification, use the
platform admin console (`/platform/admin/audit/*`, Phase 11).