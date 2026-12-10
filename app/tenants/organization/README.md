# Tenants — Organization

Branches CRUD for a tenant.

## Models
- `Branch` — a physical or logical location of a SACCO. Unique
  `code` per tenant.

## Services
- `branch_service` — create/update/activate/deactivate/delete;
  enforces code uniqueness, last-active-branch protection, and
  delete-with-users protection.

## Routes (prefix `/organization/branches`)
- `GET  /`              — list
- `GET  /new`           — create form
- `POST /new`           — create
- `GET  /<id>`          — detail
- `GET  /<id>/edit`     — edit form
- `POST /<id>/edit`     — update
- `POST /<id>/activate` — toggle on
- `POST /<id>/deactivate` — toggle off
- `GET  /<id>/delete`   — delete confirmation
- `POST /<id>/delete`   — delete

## Events
- Publishes: none (planned: `branch.created` when the savings
  module needs to react).
- Subscribes: none.

## Permissions
- `branches.read` — view list, detail.
- `branches.write` — create, edit, toggle, delete.

## Notes
- **Branch deletion is hard.** There is no soft-delete column on
  `Branch`. Deletion is refused when users are assigned. Once the
  branch is empty, deletion is final.
- **Branch-scoped user assignment** is deferred. The detail view
  shows a count only. The reassignment UI is a Phase 1 Part 11
  concern.
- **A tenant must always have at least one active branch.** This
  invariant is enforced in `branch_service.set_active()` and
  `branch_service.update()`.
- **Auto-created on provisioning.** New tenants get a default
  `HQ` branch via `BranchService.ensure_default()`, called from
  `provision_tenant`.