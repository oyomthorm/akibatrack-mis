# # ADR-0001: Modular Monolith Over Microservices

# 

# - **Status:** Accepted, implemented in Phase 0

# - **Date:** Phase 0 (design); updated at Phase 0 sign-off

# - **Deciders:** Architect, Tech Lead, Product Owner

# - **Related:** ADR-0002 (multi-tenancy), ADR-0003 (blueprint ownership)

# 

# ---

# 

# ## Context

# 

# SACCO MIS must serve many tenants from a single codebase:

# 

# - UMRA-regulated Tier-4 SACCOs with formal accounting, KYC, and

# &#x20; reporting.

# - Informal savings groups (VSLA / SILC / ROSCA) with cycle-based

# &#x20; workflows, meetings, and share-outs.

# 

# Functional scope is broad and includes:

# 

# - Identity and access (users, roles, 2FA, sessions)

# - Members and KYC

# - Savings, shares, cash

# - Loans (full lifecycle)

# - Accounting (double-entry GL, financial statements)

# - Group Edition (cycles, meetings, fines, share-outs)

# - Payments (MTN MoMo, Airtel Money)

# - Notifications (SMS, email)

# - Reports (regulatory returns, dashboards)

# - Compliance (consent, DSR, retention)

# - Member portal, USSD, REST API

# - Platform operations (tenant lifecycle, plans, billing)

# 

# The team is small: 2 backend, 1 frontend, 1 QA at MVP. Timeline to MVP

# is 16 weeks (Phases 0–6).

# 

# Three architectural styles were considered:

# 

# | Style | Description |

# |---|---|

# | Monolith | One deployable unit, no enforced module boundaries |

# | Modular monolith | One deployable unit, but with strict internal module boundaries |

# | Microservices | Many independently deployable services |

# 

# The decision affects deployment, testing, onboarding, and the pace of

# development.

# 

# ## Decision

# 

# Build a **modular monolith** in Flask.

# 

# Concretely:

# 

# - **One application factory** (`create_app` in `app/__init__.py`).

# - **One deployable unit**: a Docker image serving web, API, and Celery

# &#x20; workers via different entrypoints.

# - **Strict internal module boundaries** enforced by directory

# &#x20; structure: every feature is a self-contained blueprint under

# &#x20; `app/platform/`, `app/tenants/`, or `app/api/`.

# - **Explicit contracts between modules**:

# &#x20; - Cross-module calls go through services, not models.

# &#x20; - Side effects use signals (`app/signals.py`), not direct calls.

# &#x20; - Shared concerns live in `app/core/`.

# - **One database**: PostgreSQL 17, shared across all tenants and all

# &#x20; modules, with Row-Level Security as the isolation layer (ADR-0002).

# 

# Modules present at Phase 0:

# 

# ```

# app/

# &#x20; core/                     cross-cutting: tenancy, security, base models

# &#x20; platform/tenants/         SaaS operator: tenant lifecycle

# &#x20; platform/status/          public status page

# &#x20; tenants/identity/         users, roles, sessions, 2FA

# &#x20; tenants/dashboard/        landing pages

# &#x20; tenants/audit/            audit log model + viewer placeholder

# &#x20; tenants/accounting/       GL account model (schema only)

# &#x20; api/v1/                   REST API

# &#x20; health/                   liveness + readiness

# ```

# 

# Modules planned for later phases follow the same pattern.

# 

# ---

# 

# ## Why modular monolith

# 

# ### Team size

# 

# A team of four cannot operate a microservices fleet. Each service needs:

# 

# - Its own CI/CD pipeline.

# - Its own deployment, scaling, and monitoring.

# - A service mesh or at least an internal HTTP client library.

# - Its own database schema, migrations, and backups (or a shared DB

# &#x20; with an awkward boundary).

# - Distributed tracing to debug cross-service calls.

# 

# A modular monolith needs **one** pipeline, **one** deployment, **one**

# set of metrics. The single biggest productivity win for a small team.

# 

# ### Deployment

# 

# One container image, three entrypoints:

# 

# - `gunicorn wsgi:app` — web + API

# - `celery -A app.extensions.celery worker` — background work

# - `celery -A app.extensions.celery beat` — scheduled tasks

# 

# Every environment (dev, staging, prod) runs the same image. No version

# skew between services. No coordinated releases.

# 

# ### Debugging

# 

# A user-facing bug in a loan disbursement can be traced from the HTTP

# request, through the loan service, into the GL service, into the audit

# log, without leaving the process. One log stream, one trace, one

# debugger session.

# 

# In microservices, the same bug means correlating traces across three

# services, possibly in different timezones of deployment.

# 

# ### Testing

# 

# Integration tests run the whole app in-process:

# 

# ```python

# with app.test_client() as c:

# &#x20;   r = c.post("/members/new", data=...)

# ```

# 

# No docker-compose stack of stubbed services. No contract tests between

# services. The DB is Postgres (same as production), the app is the same

# object as in production.

# 

# ### Transactions

# 

# Multi-step operations (disburse a loan, post to GL, write audit, send

# SMS) are naturally transactional in a monolith. In a microservices

# world, they require sagas or eventual consistency — much more complex

# and much harder to reason about for financial data.

# 

# The GL *must* be consistent with the loan ledger. In a monolith, a

# single DB transaction guarantees it.

# 

# ### Growth

# 

# If a specific module becomes a bottleneck (e.g. reporting, or MoMo

# callbacks), it can be extracted later:

# 

# 1. The module already has clean boundaries (a blueprint with its own

# &#x20;  services).

# 2. Extract it into a separate service that shares the database or

# &#x20;  gets its own.

# 3. The rest of the app remains unchanged.

# 

# This is the "monolith-first" path. It's far cheaper than starting with

# microservices and merging them when the team can't keep up.

# 

# ---

# 

# ## Consequences

# 

# ### Positive

# 

# - **Fast feature velocity.** A new feature is a new folder under

# &#x20; `app/tenants/`. No service onboarding, no cross-repo coordination.

# - **One deployment artifact.** Build once, run anywhere. Simplifies

# &#x20; CI/CD and rollbacks.

# - **Simple local development.** `flask run` starts the whole app.

# &#x20; Postgres and Redis are the only dependencies.

# - **Single transaction boundary.** Financial operations stay

# &#x20; consistent by using DB transactions.

# - **Easy refactoring.** Moving code between modules is a `git mv`.

# - **Simplified observability.** One process emits logs, metrics, and

# &#x20; traces; correlation is trivial.

# - **Cheaper infrastructure.** One ECS/EKS service definition per

# &#x20; entrypoint, not per module.

# 

# ### Negative

# 

# - **Module boundaries require discipline.** Nothing physically

# &#x20; prevents a developer from importing `app.tenants.savings.models`

# &#x20; inside `app.tenants.loans`. Mitigations:

# &#x20; - `docs/18_blueprint_conventions.md` documents the rules.

# &#x20; - Code review checks the rules.

# &#x20; - Import linters (planned) will enforce them.

# - **One deploy for one change.** Any change ships the whole app. This

# &#x20; is fine at our scale; it becomes an issue only at very large team

# &#x20; sizes.

# - **Shared fate.** A memory leak in the reporting module can take down

# &#x20; the web tier. Mitigations:

# &#x20; - Celery workers are separate processes with their own queues.

# &#x20; - Memory limits and restart policies in K8s.

# &#x20; - Reports run in a dedicated worker queue from Phase 5.

# - **Scaling is coarse-grained.** We scale the whole app, not one

# &#x20; module. Fine until one module dominates load; at that point, extract

# &#x20; it.

# 

# ### Neutral

# 

# - The database is shared. This is orthogonal to the monolith-vs-services

# &#x20; decision; a modular monolith can use a single DB, and a microservices

# &#x20; fleet often ends up with a shared DB anyway (anti-pattern, but common).

# - Signals replace some direct calls. Slightly more indirection; worth

# &#x20; it for decoupling.

# 

# ---

# 

# ## Alternatives rejected

# 

# ### Alternative A — Microservices from day one

# 

# Rejected. The team is small, the domain is well-bounded, and the

# complexity cost (service mesh, distributed transactions, contract

# testing, per-service on-call) is not justified. Microservices are an

# organizational solution to a scaling problem we don't yet have.

# 

# ### Alternative B — Single monolith with no enforced boundaries

# 

# Rejected. Without a disciplined layout, a Flask app easily becomes a

# tangle of cross-imports. The blueprint conventions in `docs/18` are

# what make the modular monolith viable. Boundaries are enforced by

# convention, review, and (in future) import linters.

# 

# ### Alternative C — Django instead of Flask

# 

# Considered early. Rejected because:

# 

# - We need fine control over multi-tenancy (RLS, contextvars,

# &#x20; SQLAlchemy events). Django's ORM is less flexible for that.

# - We use SQLAlchemy 2.x's event system heavily for tenant

# &#x20; filtering, audit logging, and connection-level `SET LOCAL`.

# - Flask's smaller surface area suits a team that wants explicit

# &#x20; choices rather than framework magic.

# 

# Django's admin would have been nice, but we're building bespoke UIs

# anyway.

# 

# ### Alternative D — FastAPI

# 

# Considered. Rejected because:

# 

# - Our UI is server-rendered Jinja (ADR-0009); FastAPI is optimized for

# &#x20; JSON APIs.

# - Flask's ecosystem (Flask-Login, Flask-WTF, Flask-Migrate,

# &#x20; Flask-Limiter) is more mature for our needs.

# - The REST API can be served from Flask using Flask-JWT-Extended.

# 

# FastAPI's async-first model is unnecessary for our workload

# (mostly I/O-bound DB queries).

# 

# ### Alternative E — Serverless (Lambda, Cloud Functions)

# 

# Rejected because:

# 

# - Cold starts break the session model.

# - Long-running Celery tasks don't fit.

# - RLS requires persistent connections; serverless connection pooling

# &#x20; is awkward.

# - Cost model is unpredictable for steady traffic.

# 

# ---

# 

# ## Implementation snapshot (Phase 0)

# 

# Verified:

# 

# - `app/__init__.py` creates one Flask app with all blueprints

# &#x20; registered.

# - `docker-compose.yml` runs web + worker + beat from the same image

# &#x20; (worker and beat use `Dockerfile.worker`).

# - `pyproject.toml` sets `src = ["app", "tests"]` for ruff, and

# &#x20; `pythonpath = [".", "app"]` for pytest.

# - Every blueprint follows the layout in

# &#x20; `docs/18_blueprint_conventions.md`.

# - Signals are declared in `app/signals.py`; modules publish, other

# &#x20; modules subscribe.

# 

# Modules with clean contracts at Phase 0:

# 

# | Module | Publishes | Subscribes |

# |---|---|---|

# | `platform/tenants` | `tenant.provisioned`, `tenant.suspended` | — |

# | `tenants/identity` | `auth.login`, `auth.login_failed` | — |

# | `tenants/accounting` | (none yet) | (will subscribe to savings + loan events in Phase 5) |

# 

# ---

# 

# ## Revisit criteria

# 

# This decision should be revisited if:

# 

# - The team grows beyond \~10 engineers working on distinct domains.

# - One module's load dominates, requiring independent scaling.

# - A module needs a different runtime (e.g. ML inference).

# - Operational costs of a single large deploy exceed the cost of a

# &#x20; service mesh.

# 

# When that happens, extract the bottleneck module into a service. The

# blueprint structure already isolates it.

# 

# ---

# 

# ## References

# 

# - ADR-0002 — Multi-tenancy via shared DB + RLS

# - ADR-0003 — Blueprints own their templates

# - ADR-0009 — Jinja + HTMX over SPA

# - `docs/18_blueprint_conventions.md`

# - `docs/19_implementation_document.md`

# - `docs/20_repository_structure.md`

# - "MonolithFirst" — Martin Fowler

