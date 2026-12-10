## ADR-0062: sacco_mis_core owns the SQLAlchemy base and mixins

- **Status:** Accepted (s142)
- **Date:** 2026-12-10
- **Related:** ADR-0001, ADR-0002, ADR-0012, ADR-0016, ADR-0018, ADR-0060, ADR-0061

---

## Context

Phase C (ADR-0061) opened at s134. As of s141 close, 15 of ~35
modules are extracted to sacco_mis_core: logging, signals, redis_client,
editions, formatters, money, pagination, validators, dates, tenancy.
context, security.crypto, security.limiter. Every session followed the
same pattern: identify the pure (or Flask-context) portion of a file,
move it verbatim (or with a small inversion for coupling), keep a
compatibility shim, re-export the public surface, verify identity and
behavior.

That pattern works for:

  shape-1: pure Python. Stdlib + third-party imports only.
           Verbatim copy, shim re-export, done.

  shape-2: Flask-context. current_app.config reads, current_app.logger
           writes. Argument-injection or deferred-import pattern.

It does NOT work for shape-3: any file that inherits from db.Model.
db.Model comes from Flask-SQLAlchemy, which lives in app.extensions.db
today. sacco_mis_core cannot import Flask-SQLAlchemy and reach into
app.extensions -- that direction does not exist during package tests.

Concretely blocked by this boundary:

  app/core/models/base.py        242 lines, 9704B. Contains Base,
                                 TimestampMixin, SoftDeleteMixin,
                                 TenantMixin, and three SQLAlchemy
                                 event listeners (before_flush
                                 stamping, do_orm_execute filtering,
                                 before_cursor_execute SET LOCAL).
  app/core/models/mixins.py      246B.
  app/core/security/audit.py     22715B, 7 db.session / db.Model hits.
  app/core/security/tokens.py    revoke_all calls db.session.commit().
  app/tenants/*/models.py        ~15-20 files across tenant modules.

s138 (models/base.py) and s141 (audit.py) both correctly stopped at
this boundary with no commit. The engineering is done; the decision
is missing.

## Decision options

### Option A: package owns db, breaking migration

sacco_mis_core/db.py becomes:

  from flask_sqlalchemy import SQLAlchemy
  db = SQLAlchemy()

Requires updating `from app.extensions import db` in every route file,
service, seed script and test (~200 files) plus every model file
that does `from app.core.models.base import Base` (~200 more).

Rejected. Two sessions of mechanical churn, and the failure mode is
silent: one missed import means two SQLAlchemy metadata instances,
so db.create_all() misses tables while pytest keeps passing on a
hand-built schema. Not worth it when Option C reaches the same
end state.

### Option B: package accepts db via factory injection

sacco_mis_core/models/base.py: def make_base(db): returns Base
class derived from db.Model.

Rejected. SQLAlchemy's declarative metaclass does not compose with
factories cleanly. isinstance(obj, TenantMixin) checks in event
listeners depend on TenantMixin being the same object everywhere;
factory-created Base classes break that unless aggressively cached,
which then complicates test isolation (listeners registered on the
old Base would double-fire). Too many sharp edges.

### Option C: package owns db, monorepo re-exports (CHOSEN)

sacco_mis_core/db.py:

  from flask_sqlalchemy import SQLAlchemy
  db = SQLAlchemy()

sacco_mis_core/models/base.py: Base(db.Model) + the three mixins +
the three event listeners, moved verbatim from app/core/models/
base.py.

app/extensions.py: from sacco_mis_core.db import db (replaces
db = SQLAlchemy()).

app/core/models/base.py: shim re-exporting Base + the three mixins
+ the three event listeners from sacco_mis_core.models.base.

Every existing model file keeps `from app.core.models.base import
Base, TenantMixin` unchanged. Every db.session caller keeps `from
app.extensions import db` unchanged. Zero breakage.

### Option D: defer shape-3 permanently

Rejected. Contradicts ADR-0060 Path A intent (which lists app/core/
models as extractable). Also re-imports a problem Phase D would hit:
if git filter-repo forks the repo without model base traveling with
the package, every fork re-implements Base + mixins + listeners,
defeating the point of Phase C.

## Decision

Phase C adopts Option C. sacco_mis_core.db becomes the canonical
SQLAlchemy instance. sacco_mis_core.models.base holds Base + the
three mixins + the three event listeners. app.extensions.db is a
re-export. app.core.models.base is a shim.

Migration shape:

  s142 (this ADR): write ADR-0062, commit. No code changes.

  s143: extract sacco_mis_core/db.py and sacco_mis_core/models/base.
        py; rewrite app/extensions.py to import db from the package;
        rewrite app/core/models/base.py as a shim. Verify with
        existing tests (2522 collected, targeted RLS invariants,
        boot check). One commit, same shape as s134-s141.

  s144+: extract additional model infrastructure by demand:
        - app/core/models/mixins.py (246B, clean)
        - app/tenants/*/models.py one at a time
        - the model layer is edition-specific enough that wholesale
          extraction is not necessary; extract on demand as pilot
          deployment needs arise.

Key property: sacco_mis_core/models/base.py can be extracted in a
single s143 session using exactly the pattern that worked for s136
tenancy.context and s137 editions. The three event listeners already
depend on sacco_mis_core.tenancy.context.get_tenant_id (extracted
s136). Only current_app references remain, and those are Flask-
context-sensitive and stay via the same try/except pattern.

## Consequences

### Positive

- Unblocks shape-3. s143 can proceed under Option C.

- Zero breakage. Migration protocol: package owns the canonical
  instance, monorepo re-exports, existing importers unchanged, shim
  stays for the rest of Phase C. Same protocol that worked for
  logging, signals, redis_client, tenancy.context, editions, and
  every security module so far.

- Future tests unaffected. db.create_all() still finds one Base,
  one metadata, one session, one set of event listeners -- same
  instance, reachable through a different import path.

- Phase D prep is real. If git filter-repo happens at trigger time,
  sacco_mis_core/ contains db, Base, mixins, listeners, and all
  pure modules -- the shared core that ADR-0060 Path A describes.
  Edition-specific models stay per-fork.

### Negative

- Slight indirection. app.extensions.db is now a re-export instead
  of an assignment. A grep for `db = SQLAlchemy()` finds only one
  location (sacco_mis_core/db.py). Readers unfamiliar with the
  pattern follow the shim docstring.

- Flask-SQLAlchemy initialization order matters. sacco_mis_core.db
  must exist before any model imports it, guaranteed by import
  order: app.extensions imports sacco_mis_core.db; app/core/models/
  base (imported later, from app/__init__.py) imports from app.
  extensions.db. Same dependency chain as today.

### Neutral

- Migration is incremental. s143 extracts db + models/base; s144+
  take model files one at a time. No wholesale model extraction
  required.

- Test fixtures unchanged. tests/conftest.py already imports db
  from app.extensions; that still works via the re-export.

## Alternatives rejected

- Option A: too much mechanical churn, two-instance silent bug risk.
- Option B: SQLAlchemy metaclass does not compose with factories.
- Option D: defers the strategic Phase C goal.

---

*End of ADR-0062.*
