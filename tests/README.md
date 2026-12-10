# Tests: tenancy rearm pattern

## Why this exists

`use_tenant()` is a context manager. It sets the tenancy
ContextVar on enter and clears it on exit. A fixture that
wraps work in `use_tenant(...)` returns to the caller with
the tenant context cleared.

Post-s88, `make_disbursed_loan` drives disbursement through
the direct service layer. Each step wraps a `use_tenant`
boundary; on return, the tenant context is cleared.

Pre-s88, this was masked by implicit per-HTTP-request
session resets. The s88 direct-service refactor removed
that accident. Today, any test body that reads the ORM
after a `make_disbursed_loan` or `make_test_loan` call,
and outside its own explicit `use_tenant` block, will
fail at the first post-fixture DB read.

## The rearm idiom

Two shapes. Both set the tenant ContextVar.

### Integration flavour (8 files)

```python
def _activate(app, tenant):
    from app.core.tenancy.context import set_tenant
    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)
```

Call it inside with-app-app-context blocks, immediately
after any `make_test_loan()` or `make_disbursed_loan()`
call, or after a `use_tenant(...)` block exits.

### Unit flavour (test_governance_service.py:78)

```python
def _activate(tenant):
    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)
```

Same body, no app param: caller already owns app context.

`_activate` is per-file local (copied, not imported).
Promoting it to a shared helper is future refactor. Until
then, copy the snippet verbatim.

## When to commit

`_activate` sets the ContextVar but does not flush or
commit. Add `db.session.commit()` after `_activate` only
when the next step needs pending state to reach the DB:

- a follow-up query opening a fresh session
- a subprocess that must see the fixture writes
- assertions against state the test itself just mutated

For a read-only assertion immediately after the fixture,
`_activate` alone is enough.

## Over-application safe; under-application not

- Over-apply: calling `_activate` when context is already
  set is a no-op. Use defensively when unsure.
- Under-apply: skip the rearm and the failure surfaces at
  the first post-fixture DB read, traceback pointing at
  the read, not the missing rearm. Slow to diagnose unless
  you know the pattern.

## Reference

- s88 [112] close: commit `4d795ac` (direct-service
  `make_disbursed_loan` refactor).
- 12 rearm sites added across 6 files in that commit.
- Trap register: section 2.24 in
  `docs/debt/94-powershell-conventions.md`.
