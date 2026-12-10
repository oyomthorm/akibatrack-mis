# Platform — Status

Public-facing system status page. A single-page view of service
availability that anyone (customer, prospect, support staff) can reach
without authentication.

Phase 0 delivers a static "All systems operational" page. Phase 11
wires it to real health checks, incident tracking, and maintenance
windows.

---

## Purpose

Customers and prospects deserve to know, without raising a ticket:

1. **Is the service up right now?**
2. **Was there an outage?** When, how long, what was affected.
3. **Is maintenance planned?** When, what, expected impact.

The status page is a trust signal. For a financial system, an
available, honest status page is more valuable than a glossy marketing
page.

---

## Routes

Registered at `/status`. Public — no login, no tenant required.

| Method | Path | Handler | Notes |
|---|---|---|---|
| GET | `/` | `public()` | Current status overview |

`before_request` in `app/__init__.py` treats `/status/` as a public
endpoint: it does not require a resolved tenant.

Phase 11 adds:

| Method | Path | Notes |
|---|---|---|
| GET | `/history` | Past incidents |
| GET | `/incident/<id>` | Incident detail |
| GET | `/subscribe` | Email subscription to updates |
| GET | `/.json` | Machine-readable status (used by the marketing site) |

---

## Templates

Lives under `app/platform/status/templates/status/`.

Phase 0:

- `public.html` — static "All systems operational" card

Phase 11 adds:

- `incident_list.html`
- `incident_detail.html`
- `subscribe.html` — email subscription form for incident
  notifications. **This is the status page's own future file, not the
  `subscribe.html` stub that was removed from `app/platform/plans/` in
  Phase 1 Part 3.**

---

## Models (Phase 11)

None yet. Phase 11 adds:

| Model | Table | Purpose |
|---|---|---|
| `Incident` | `platform_incidents` | One row per incident (opened, acknowledged, resolved) |
| `IncidentUpdate` | `platform_incident_updates` | Timeline of updates per incident |
| `Maintenance` | `platform_maintenance` | Scheduled maintenance windows |
| `StatusSubscriber` | `platform_status_subscribers` | Email subscribers |

These tables are **platform-scoped**, not tenant-scoped. They have no
`tenant_id` and are not RLS-protected. Access is controlled by
platform-admin permissions.

---

## Services (Phase 11)

- `IncidentService` — open, update, resolve, list.
- `MaintenanceService` — schedule, publish, mark complete.
- `StatusAggregator` — polls `/health/ready` on each service and
  produces the machine-readable status.

---

## Health checks (Phase 11 integration)

The `/status` page and `/health/ready` are related but distinct:

| Endpoint | Audience | Purpose |
|---|---|---|
| `/health/ready` | Kubernetes, load balancer | Binary ready/not-ready for routing |
| `/health/live` | Kubernetes | Liveness probe |
| `/status/` | Humans | Aggregate view of service health |
| `/status/.json` | Marketing site, mobile | Machine-readable summary |

The status page calls the internal readiness checks (DB, Redis, queues,
external providers) and rolls them up into a single colour.

---

## Permissions

The public page requires no authentication.

Platform-admin operations (creating incidents, scheduling maintenance)
require:

- `platform.incidents.write`
- `platform.maintenance.write`

These live in the platform admin role. Tenant users never interact with
this module except to view the public page.

---

## Events

None. The status page is read-only from the outside.

Phase 11 publishes:

| Signal | When |
|---|---|
| `incident.opened` | Incident created |
| `incident.resolved` | Incident marked resolved |
| `maintenance.scheduled` | Maintenance window created |

Subscribers (email service) listen to these to notify subscribers.

---

## Migrations

None in Phase 0. Phase 11 adds `platform_incidents`,
`platform_incident_updates`, `platform_maintenance`, and
`platform_status_subscribers`.

---

## Tests

Phase 0:

- `tests/integration/test_status_page.py` (to add): `GET /status/`
  returns 200 without a tenant context.

Phase 11 adds:

- Incident lifecycle (open → acknowledged → resolved)
- Subscriber notification on incident open/resolve
- Machine-readable JSON shape stability

---

## Notes for future contributors

- **This page is public.** Anything on it is visible to the internet.
  Do not include tenant names, member counts, or any PII — even in
  the incident descriptions.
- **Keep it fast.** The status page should render in under 200 ms
  even when the primary database is degraded. Cache aggressively.
- **Degraded ≠ down.** Report "Degraded performance" and "Partial
  outage" as distinct states. Blanket "everything is broken" is
  rarely accurate.
- **Prefer honesty.** If a service is down and we know it, say so.
  Customers forgive transparency. They do not forgive finding out from
  a Twitter thread.
- **The status page is a target.** Do not connect it to internal
  systems that could leak. It hits only the health endpoints, which
  return static strings.