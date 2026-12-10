\# Tenants — Dashboard



The landing page for logged-in users after authentication. Displays

role-specific KPIs and shortcuts. Phase 0 delivers the routing and a

placeholder template; Phase 1+ fills in real widgets.



\---



\## Purpose



A dashboard is the first thing a user sees after login. It answers

three questions quickly:



1\. \*\*Where am I?\*\* Which tenant, which role, which branch.

2\. \*\*What needs attention now?\*\* Today's collections, pending

&#x20;  approvals, arrears, alerts.

3\. \*\*Where do I go next?\*\* Shortcuts to the most common actions for

&#x20;  the user's role.



The content is \*\*role-driven\*\*. A teller sees cash box and today's

transactions. A manager sees PAR, approvals, and branch performance.

An auditor sees recent audit activity and export links.



\---



\## Routes



Registered at `/`.



| Method | Path | Handler | Notes |

|---|---|---|---|

| GET | `/` | `index()` | Requires login and a resolved tenant |



The route is `@login\_required`. If the request has no tenant context,

`before\_request` in `app/\_\_init\_\_.py` aborts with a 404 (matches the

platform-wide rule that private routes need a tenant).



\---



\## Templates



Lives under `app/tenants/dashboard/templates/dashboard/`.



Phase 0:



\- `index.html` — a single placeholder page that greets the user and

&#x20; shows the tenant name.



Phase 1 adds role-specific variants:



\- `sacco.html` — SACCO Edition dashboard

\- `group.html` — Group Edition dashboard

\- `teller.html` — Teller-focused view

\- `officer.html` — Loan officer view

\- `accountant.html` — Accountant view



And a components subfolder:



\- `components/kpi\_card.html`

\- `components/sparkline.html`

\- `components/par\_widget.html`



The route picks the template based on `current\_user.role.name` and the

tenant's edition.



\---



\## Services



None yet. Phase 1+ adds:



\- `KpiService` — computes dashboard metrics (cached in Redis with a

&#x20; 60-second TTL per tenant).

\- `SaccoDashboardService` — assembles the SACCO Edition dashboard.

\- `GroupDashboardService` — assembles the Group Edition dashboard.



\### Phase 1 KPI set (SACCO Edition)



| KPI | Source |

|---|---|

| Total members | `members` count |

| Total savings | `SUM(savings\_accounts.balance)` |

| Total shares | `SUM(share\_accounts.total\_value)` |

| Loans outstanding | `SUM(loans.outstanding\_balance)` where status active |

| PAR 30 | `portfolio\_at\_risk(30)` (Phase 4) |

| Today's collections | `SUM(savings\_transactions.amount)` where deposit, today |

| Pending loan approvals | count of loans in status `submitted` |

| Cash position | `SUM(gl\_accounts.balance)` for asset accounts (Phase 5) |



\### Phase 1 KPI set (Group Edition)



| KPI | Source |

|---|---|

| Active members | `members` count |

| Current cycle | `groups\_cycles` where status active |

| Box balance | computed from today's meeting (Phase 6) |

| Next meeting | `groups\_meetings` where status open (Phase 6) |

| Share-out estimate | projected at cycle end (Phase 6) |



All KPI values are aggregated \*\*within the current tenant only\*\*. The

`TenantMixin` filter and RLS make this automatic.



\---



\## Caching



Dashboard KPIs are read-heavy and cache-friendly. Plan:



\- Cache key: `t:<tenant\_id>:dash:<role>:<date>` — namespaced by tenant.

\- TTL: 60 seconds.

\- Invalidation: on any write in the tenant (a `cache.invalidate` call

&#x20; from the audit listener or from services that touch money).

\- Storage: `app/redis\_client.py` (namespaced).



Phase 0 has no caching. It arrives with real KPIs in Phase 1.



\---



\## Permissions



The dashboard is accessible to any authenticated user of a tenant. No

special permission. The \*\*content\*\* differs by role; the route itself

is common.



Individual widgets may require a permission (e.g. PAR requires

`report.read`). If the user lacks the permission, the widget is

omitted, not hidden by CSS.



\---



\## Events



None. The dashboard is a read-only view.



\---



\## Migrations



None. The dashboard owns no tables.



\---



\## Tests



Phase 0:



\- Implicit — `test\_login.py::test\_login\_success` asserts that login

&#x20; redirects into the app (the dashboard is the redirect target).



Phase 1 adds:

\- `test\_dashboard\_render.py` — each role renders without errors

\- `test\_dashboard\_tenant\_scope.py` — KPI numbers reflect only the

&#x20; current tenant, even when a sibling tenant has more data



\---



\## Notes for future contributors



\- \*\*Do not hard-code numbers.\*\* Every KPI comes from a service, is

&#x20; computed within the request tenant, and is cached with a

&#x20; tenant-namespaced key.

\- \*\*Respect role and edition.\*\* A Group Edition tenant never sees a

&#x20; PAR widget. A teller never sees the balance sheet. Filter by

&#x20; `role.name` and `g.tenant.edition`.

\- \*\*Watch performance.\*\* The dashboard is the most-hit page. Avoid

&#x20; unbounded queries; always aggregate with `SUM`/`COUNT` in SQL, not

&#x20; in Python.

\- \*\*Timezones.\*\* "Today" means today in `Africa/Kampala`, not UTC.

&#x20; Convert with `app/core/utils/dates.py` helpers.

\- \*\*Progressive rendering.\*\* If a widget is slow (e.g. PAR over a large

&#x20; portfolio), render the page first and load the widget via HTMX

&#x20; (Phase 1+).

