"""Tests for Phase 7.0 Celery infrastructure (ADR-0048, §R1).

Covers: accessor kill-switch, task module import safety, placeholder
return shape, and ContextTask tenant-restore behavior. The last is the
one that verifies ADR-0048's RLS caveat: when a task runs with
__tenant_id__, does the tenant get restored before the body sees it?
"""

from celery import Celery


def test_get_celery_returns_none_in_test_config(app):
    """TESTING=True is one of celery_init_app's kill switches."""
    from app.tasks.celery_app import get_celery

    with app.app_context():
        assert get_celery() is None


def test_notification_tasks_module_imports(app):
    """Importing task modules outside any app context is safe."""
    # Deliberately not using app.app_context() here — modules must import
    # cleanly with no active context (worker bootstrap may not have one).
    from app.tasks import notification_tasks

    assert callable(notification_tasks.deliver_sms)
    assert callable(notification_tasks.register)


# test_deliver_sms_returns_placeholder_shape was removed in Phase 7.3.
# deliver_sms now delegates to SmsService.send() (real pipeline); its
# behavior is covered by test_notification_tasks.py::test_deliver_sms_runs_pipeline.
# The placeholder-shape assertion tested a Phase 7.0 stub that no longer
# exists.


def test_register_attaches_task_to_given_celery(app):
    """register() wires deliver_sms into a caller-supplied Celery."""
    from app.tasks import notification_tasks

    throwaway = Celery("test", broker="memory://")
    notification_tasks.register(throwaway)

    # Registered under the exact name that extensions.py routes to "notify"
    assert "app.tasks.notification_tasks.deliver_sms" in throwaway.tasks


def test_context_task_restores_tenant_before_body(app, tenant):
    """The __tenant_id__ kwarg must set tenant context before the body runs.

    This is the RLS caveat from ADR-0048: ContextTask's tenant restore
    is the mechanism that lets tasks see tenant-scoped data. Verifying
    it on a throwaway Celery closes the "unverified" flag in the ADR.
    """
    from app.core.tenancy.context import get_tenant_id
    from app.extensions import _make_context_task

    seen = {}

    throwaway = Celery("test", broker="memory://")
    throwaway.Task = _make_context_task(app, throwaway)

    @throwaway.task(name="test.capture_tenant")
    def _capture():
        seen["tenant_id"] = get_tenant_id()
        return seen["tenant_id"]

    # Eager mode: task runs synchronously, context propagates
    throwaway.conf.task_always_eager = True

    result = _capture.apply(kwargs={"__tenant_id__": tenant["id"]}).get()
    assert result == tenant["id"]
    assert seen["tenant_id"] == tenant["id"]


def test_context_task_clears_tenant_after_body(app, tenant):
    """After a task with __tenant_id__ finishes, tenant context is cleared.

    Without this, the next task on the same worker thread inherits the
    previous task's tenant -- cross-tenant leak per T10 in
    docs/13_threat_model.md.
    """
    from app.core.tenancy.context import get_tenant_id
    from app.extensions import _make_context_task

    seen = []
    throwaway = Celery("test", broker="memory://")
    throwaway.Task = _make_context_task(app, throwaway)

    @throwaway.task(name="test.capture_tenant_progression")
    def _capture():
        seen.append(get_tenant_id())

    throwaway.conf.task_always_eager = True

    _capture.apply(kwargs={"__tenant_id__": tenant["id"]}).get()
    _capture.apply().get()

    assert seen[0] == tenant["id"], "first task must see its tenant"
    assert seen[1] is None, (
        f"second task inherited stale tenant; saw {seen[1]!r} " f"(full sequence: {seen})"
    )


def test_context_task_clears_platform_admin_even_if_task_forgot(app):
    """Defense-in-depth: ContextTask clears platform_admin on exit, even if
    the task body set it without clearing.

    A future task author might set platform_admin for a cross-tenant query
    and forget the finally-block. The base class owns cleanup so this
    cannot leak to the next task on the same worker.
    """
    from app.core.tenancy.context import is_platform_admin, set_platform_admin
    from app.extensions import _make_context_task

    seen = []
    throwaway = Celery("test", broker="memory://")
    throwaway.Task = _make_context_task(app, throwaway)

    @throwaway.task(name="test.forgetful_admin_set")
    def _forgetful():
        set_platform_admin(True)
        seen.append(is_platform_admin())

    @throwaway.task(name="test.observe_admin")
    def _observe():
        seen.append(is_platform_admin())

    throwaway.conf.task_always_eager = True

    _forgetful.apply().get()
    _observe.apply().get()

    assert seen == [True, False], f"platform_admin leaked between tasks; saw {seen}"
