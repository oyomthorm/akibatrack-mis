# ADR-0009: Server-Rendered UI (Jinja + HTMX) Over a JavaScript SPA



- **Status:** Accepted, implemented in Phase 0 (Jinja + Bootstrap);

&#x20; HTMX + Alpine.js to be added in Phases 1–2

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Tech Lead, Product Owner

- **Related:** docs/18_blueprint_conventions.md, ADR-0008 (sessions)



---



## Context



SACCO MIS has two distinct user populations with very different

devices, networks, and technical proficiency.



### SACCO staff



- **Tellers and loan officers**: often use shared office PCs, sometimes

&#x20; tablets, in branches with intermittent internet.

- **Managers and accountants**: desktops in offices with reliable

&#x20; connectivity.

- **Auditors**: occasional use, mostly read-only.

- Task-oriented: they open the app to do one thing (deposit, view a

&#x20; report, approve a loan), then leave.



### Group members and group leaders



- **Group secretaries**: one phone per group, sometimes a shared

&#x20; feature phone or low-end Android; SMS/USSD are primary channels.

- **Individual members**: smartphones with 2G/3G coverage in rural

&#x20; areas; data cost is a real constraint.

- Task-oriented: check a balance, apply for a loan, see a due date.



### Constraints



- **Bandwidth**: rural Uganda has metered, sometimes slow connections.

&#x20; A 2 MB JavaScript bundle is unacceptable on a 2G link.

- **Device age**: low-end Android phones, cheap tablets, old Windows

&#x20; PCs.

- **Team size**: 2 backend, 1 frontend, 1 QA at MVP. A full SPA with a

&#x20; separate build pipeline and state-management layer is a poor fit for

&#x20; this team.

- **SEO**: public marketing pages (`/platform/tenants/signup`, `/status`,

&#x20; later `/pricing`) benefit from server-rendered HTML.

- **Time to MVP**: 16 weeks for Phases 0–6. Every extra layer costs

&#x20; weeks.



Three broad approaches were considered:



| Approach | Description |

|---|---|

| Server-rendered | Jinja templates rendered on the server; HTML over the wire |

| Hybrid (HTMX + Alpine) | Server-rendered with small JS enhancements and AJAX fragments |

| Single Page Application (SPA) | React/Vue/Svelte rendering entirely in the browser; JSON over the wire |



## Decision



**Server-render the HTML with Jinja2, layer HTMX on top for interactivity,

and use Alpine.js only for small local state where needed.**



Concretely:



- **Jinja2** renders every page. The base layout is in

&#x20; `app/core/templates/layouts/base.html`.

- **Bootstrap 5** provides the CSS foundation (Phase 0). Tailwind can be

&#x20; layered in later if desired, without changing the rendering model.

- **HTMX** will handle dynamic page updates in Phases 1–2:

&#x20; - inline form validation without a full reload

&#x20; - modal dialogs (add member, quick payment)

&#x20; - live search results

&#x20; - paginated lists

&#x20; - partial page refresh after an action

- **Alpine.js** will be added alongside HTMX for the small amount of

&#x20; local UI state (dropdown open/closed, tabs, client-side money

&#x20; formatting). No global store, no router.

- **No build step for JavaScript** at MVP. HTMX and Alpine are loaded

&#x20; as static files (self-hosted, \~15 KB + \~10 KB gzipped).

- **Templates live inside their blueprint** (see ADR-0003), keeping

&#x20; module ownership obvious.



JSON APIs remain available at `/api/v1` for future mobile apps, but

they are not the primary UI channel.



---



## Why this model



### Bandwidth



A typical page in this model is:



- HTML: 20–60 KB uncompressed, 5–15 KB gzipped.

- CSS (Bootstrap subset): 25 KB gzipped.

- JS (HTMX + Alpine + app.js): \~25 KB gzipped.

- **Total first-load**: under 70 KB gzipped.



A React SPA of similar feature scope is typically 200–400 KB gzipped

just for the framework and router, before any business code. On a

metered 3G connection, this difference is tangible.



### Device support



The server renders HTML; the browser only needs to parse it. Any browser

from the last 10 years works. A modern SPA often requires a recent

V8-class engine or transpilation back to ES5 with polyfills — extra

build complexity we do not need.



### Team size



With server-rendered templates, the same developer writes the route,

the service, the template, and the tests. There is no coordination

overhead between a frontend and a backend team.



### Time to MVP



Every hour spent building a separate SPA toolchain (bundler, dev server,

state library, API contract tests) is an hour not spent on SACCO

features. The 16-week MVP target depends on this decision.



### Progressive enhancement



HTMX progressively enhances the same HTML that is served on first load.

If JavaScript fails to load, the app still works — forms post

normally, links navigate normally. This is a genuine availability

property, not a marketing claim.



### SEO and marketing



Public pages (`/platform/tenants/signup`, `/status`, later `/pricing`,

`/docs`) are real HTML. Search engines and link previews work without

prerendering infrastructure.



---



## Why HTMX specifically



- **Small**: \~15 KB minified and gzipped.

- **Composable**: any HTML element can trigger a request and swap a

&#x20; fragment. No global state, no router.

- **Server-driven**: the same Jinja partials that render full pages

&#x20; render fragments. No duplicated templates between server and client.

- **Well-supported**: HTMX 1.x is stable and widely used in the

&#x20; Django, Rails, and Flask communities.

- **Fits the mental model**: routes return either full HTML (for

&#x20; navigations) or fragments (for HTMX requests), decided by the

&#x20; `HX-Request` header.



Example flow:



```html

<form hx-post="/members/new"

&#x20;     hx-target="#member-form"

&#x20;     hx-swap="outerHTML">

&#x20; ...

</form>

```



On submit, HTMX sends the form to the same route. The route detects

`HX-Request` and returns just the form fragment (with errors), instead

of the whole page. On success, it returns a redirect response and HTMX

navigates the browser.



The route handler is the same in both cases; only the response template

differs.



## Why Alpine.js for the small bits



Some UI state is purely local and does not belong on the server:



- Which dropdown is open.

- Which tab is active.

- A live money formatter as the user types.

- A confirmation checkbox that gates a submit button.



Alpine handles these with 2–5 lines of HTML attributes, without

requiring a build step or a global state container. It is \~10 KB

gzipped and works alongside HTMX without conflict.



Rule of thumb:



- **State that another user could observe** → server (HTMX).

- **State that only this browser cares about** → Alpine.



---



## Consequences



### Positive



- **Fast initial load.** Under 70 KB gzipped for the whole app shell.

- **Works on old devices.** No transpilation or polyfill layer.

- **Small team friendly.** One language, one rendering pipeline, one

&#x20; test strategy.

- **Progressive enhancement.** The app works without JavaScript for

&#x20; most flows.

- **SEO-friendly** for public pages.

- **Simpler auth integration.** Sessions (ADR-0008) work naturally;

&#x20; no separate SPA auth dance.

- **No CORS for the UI.** Same-origin requests; CSRF via SameSite +

&#x20; token, no cross-origin token exchange.

- **Templates are the contract.** Server-rendered partials serve both

&#x20; full pages and HTMX fragments — one source of truth.



### Negative



- **Rich interactivity is harder than with a modern SPA framework.**

&#x20; Complex drag-and-drop, live collaborative editing, and rich data

&#x20; grids are more effort. Mitigation: those patterns are rare in a

&#x20; SACCO MIS. Where needed, a small Alpine component or a scoped

&#x20; JavaScript module handles them.

- **No shared component library across a large frontend team.**

&#x20; Mitigation: with one frontend developer, the shared library is the

&#x20; Jinja `components/` directory, which is simpler to enforce.

- **HTMX has a learning curve** for developers used to SPA patterns.

&#x20; Mitigation: the mental model is "HTML over the wire", which is

&#x20; simpler than SPA state management once understood.

- **Not ideal for eventual offline-first mobile apps.** The member

&#x20; PWA and mobile app (Phases 8, v1.2) will use the REST API

&#x20; (`/api/v1`), which is built independently.



### Neutral



- Public marketing pages are already static HTML; nothing changes.

- The REST API is available for future mobile clients, third-party

&#x20; integrations, and the USSD gateway.



---



## Alternatives rejected



### Alternative A — React SPA



Rejected because:



- Bundle size (200+ KB gzipped) is unacceptable on rural 3G.

- Requires a separate build pipeline, dev server, state library, and

&#x20; routing layer — a poor fit for a 4-developer team in 16 weeks.

- Introduces CORS, token storage in the browser, and a second auth

&#x20; model (Sessions on the server + JWTs in the SPA).

- The SACCO staff apps are task-oriented, not dashboard-heavy; SPAs

&#x20; shine on dashboards.



### Alternative B — Vue or Svelte SPA



Same objections as React, plus a smaller ecosystem for the Django/

Flask community, which reduces available reference material.



### Alternative C — Server-rendered with jQuery



Rejected because:



- jQuery is fine for what it does, but HTMX expresses the same

&#x20; server-driven updates with less code and clearer intent.

- Alpine gives better structure for local state than hand-written

&#x20; jQuery.



### Alternative D — LiveView-style architecture (Phoenix, Livewire)



Rejected because we are a Flask project. HTMX is the closest

equivalent; adopting LiveView would mean adopting a different

framework and rewriting the backend.



### Alternative E — Server-rendered + WebSockets for updates



Rejected at MVP because HTMX polling and SSE cover the interactive

cases (live status, notifications) without maintaining a socket layer.

WebSockets may be added later for specific features (e.g. a shared

meeting view for group members) without changing the overall model.



---



## What "Jinja + HTMX + Alpine" means in practice



### Template layout



- **Full pages**: `{% extends "layouts/base.html" %}`

- **HTMX fragments**: `{% extends "layouts/fragment.html" %}` (a

&#x20; minimal layout with no `<html>`, `<head>`, or nav) — or just a

&#x20; partial included by the parent.

- **Reusable components**: `{% include "components/<name>.html" %}`.



### Route pattern



A single route serves both full and fragment responses:



```python

@bp.route("/members/new", methods=["GET", "POST"])

@login_required

def create():

&#x20;   form = MemberForm()

&#x20;   if form.validate_on_submit():

&#x20;       member = member_service.create(form)

&#x20;       if request.headers.get("HX-Request"):

&#x20;           return Response(status=200, headers={"HX-Redirect": url_for(...)})

&#x20;       return redirect(url_for(...))



&#x20;   if request.headers.get("HX-Request"):

&#x20;       return render_template("members/_form.html", form=form)

&#x20;   return render_template("members/new.html", form=form)

```



The service layer is identical in both cases.



### Static assets



- **No bundler.** Files under `static/` are served directly by Flask

&#x20; (dev) or Nginx (production).

- **Cache busting** via Flask's `url_for('static', filename=...,

&#x20; v=<git-sha>)` parameter or Nginx `Cache-Control` with content

&#x20; hashing at deploy time.

- **Self-hosted libraries**: HTMX and Alpine are vendored in

&#x20; `static/js/`, not loaded from a CDN. This avoids external

&#x20; dependencies and CDN-blocked environments.



### Testing



- Jinja templates are tested via Flask's test client:

&#x20; - Request the route.

&#x20; - Assert on the rendered HTML using simple substring checks or

&#x20;   `BeautifulSoup`.

&#x20; - No headless browser needed for most tests.

- A small Playwright suite (Phase 11) covers the critical end-to-end

&#x20; flows: signup, login, one deposit, one loan.



---



## Implementation snapshot (Phase 0)



Present:



- Jinja2 rendering via Flask

- Bootstrap 5 for layout and components (loaded from CDN in dev)

- `app/core/templates/` with layouts, components, errors

- One template set per blueprint under `templates/<blueprint>/`

- Static assets under `app/static/` and per-blueprint `static/`



To add in Phase 1:



- `static/js/htmx.min.js` (self-hosted)

- `static/js/alpine.min.js` (self-hosted)

- A `fragment.html` layout for HTMX partials

- HTMX-based member form, quick search, list pagination

- Alpine for dropdown menus and client-side money formatting



To add in later phases:



- PWA service worker (Phase 8) for offline queue

- Playwright end-to-end tests (Phase 11)



---



## Revisit criteria



This decision should be revisited if:



- A core SACCO workflow genuinely requires rich client-side

&#x20; interactivity that HTMX and Alpine cannot support at acceptable

&#x20; effort (unlikely — SACCO workflows are task-oriented).

- The frontend team grows to 4+ developers and a shared component

&#x20; library becomes more valuable than the current template-driven

&#x20; model.

- Public marketing pages need a fully client-side experience

&#x20; (unlikely — marketing wants static, fast, SEO-friendly pages).

- A specific integration partner requires an embeddable widget hosted

&#x20; on the SACCO's site (would be built as a separate widget, not by

&#x20; changing the core UI model).



---



## References



- ADR-0003 — Blueprints own their templates

- ADR-0008 — Server-side sessions in Redis

- `docs/18_blueprint_conventions.md`

- `docs/19_implementation_document.md`

- `docs/20_repository_structure.md`

- HTMX documentation

- Alpine.js documentation

- Flask templating documentation

