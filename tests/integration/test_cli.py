"""CLI tests — first in the repo; establishes the test_cli_runner pattern.

Uses Flask's app.test_cli_runner() (Click's CliRunner under the hood).
The runner invokes commands in-process with the app context established
by the @with_appcontext decorator, so no subprocess and no shell-out.

Cleanup: none. The 'tenants' table has 15+ RLS-scoped FK children
(tenant_configs, branches, users, gl_accounts, subscriptions, ...)
without ON DELETE CASCADE, so a full delete requires use_tenant()
context on each child table first. That is exactly why the central
wipe (see docs/23_handoff.md, "Test writing") does not cover the
'tenants' table. Each test uses a uuid-tagged slug so re-runs never
collide; the row remains after the test finishes and is harmless.

Three tests:
- SACCO default: no --edition flag -> edition == "sacco"
- GROUP: --edition group -> edition == "group" (item 6 verification)
- Duplicate slug: second create exits non-zero with clean message
"""

from __future__ import annotations

import uuid


def _tag():
    return uuid.uuid4().hex[:8]


def test_create_tenant_sacco_default(app):
    """create-tenant with no --edition produces a SACCO tenant."""
    from app.platform.tenants.models import Tenant

    tag = _tag()
    slug = f"cli-sacco-{tag}"
    email = f"cli-sacco-{tag}@test.ug"

    runner = app.test_cli_runner()
    result = runner.invoke(
        args=[
            "create-tenant",
            f"--slug={slug}",
            "--name=CLI SACCO Test",
            "--admin-email=" + email,
            "--admin-password=test-pass-1",
        ]
    )
    assert result.exit_code == 0, (
        f"create-tenant exited {result.exit_code}\n"
        f"output: {result.output!r}\n"
        f"exception: {result.exception!r}"
    )
    with app.app_context():
        t = Tenant.query.filter_by(slug=slug).first()
        assert t is not None, f"tenant {slug!r} not created"
        assert t.edition == "sacco", f"default edition should be 'sacco', got {t.edition!r}"


def test_create_tenant_group(app):
    """Item 6 verification: create a Group Edition tenant via CLI."""
    from app.platform.tenants.models import Tenant

    tag = _tag()
    slug = f"cli-group-{tag}"
    email = f"cli-group-{tag}@test.ug"

    runner = app.test_cli_runner()
    result = runner.invoke(
        args=[
            "create-tenant",
            f"--slug={slug}",
            "--name=CLI Group Test",
            "--edition=group",
            "--admin-email=" + email,
            "--admin-password=test-pass-1",
        ]
    )
    assert result.exit_code == 0, (
        f"create-tenant --edition group exited {result.exit_code}\n"
        f"output: {result.output!r}\n"
        f"exception: {result.exception!r}"
    )
    with app.app_context():
        t = Tenant.query.filter_by(slug=slug).first()
        assert t is not None, f"tenant {slug!r} not created"
        assert t.edition == "group", f"edition should be 'group', got {t.edition!r}"


def test_create_tenant_duplicate_slug_fails(app):
    """Second create-tenant with same slug exits non-zero, no traceback."""
    tag = _tag()
    slug = f"cli-dup-{tag}"

    runner = app.test_cli_runner()
    first = runner.invoke(
        args=[
            "create-tenant",
            f"--slug={slug}",
            "--name=First",
            "--admin-email=cli-dup-first-" + tag + "@test.ug",
            "--admin-password=test-pass-1",
        ]
    )
    assert first.exit_code == 0, (
        f"setup invocation failed: exit={first.exit_code}\n"
        f"output: {first.output!r}\n"
        f"exception: {first.exception!r}"
    )

    second = runner.invoke(
        args=[
            "create-tenant",
            f"--slug={slug}",
            "--name=Second",
            "--admin-email=cli-dup-second-" + tag + "@test.ug",
            "--admin-password=test-pass-1",
        ]
    )
    assert second.exit_code != 0, (
        f"duplicate slug should exit non-zero, got {second.exit_code}\n"
        f"output: {second.output!r}"
    )
    assert (
        "already exists" in second.output.lower()
    ), f"expected 'already exists' in output, got {second.output!r}"
