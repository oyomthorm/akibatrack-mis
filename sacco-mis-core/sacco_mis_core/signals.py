"""
App-wide signals. Use blinker so publishers and subscribers stay decoupled.

Naming: ``<resource>.<verb>``. Signal objects are module-level so
``from app.signals import tenant_suspended`` works everywhere.

Adding a signal:

1. Declare it here with a clear name in the domain language.
2. Document its payload in a comment next to it.
3. Publish it with ``signal.send(sender=None, **payload)``.
4. Subscribers live in the receiving module — never import the
   publisher's models directly; use the payload.

See docs/18_blueprint_conventions.md §12.
"""

from blinker import Namespace

signals = Namespace()

# Savings
savings_deposited = signals.signal("savings.deposited")
savings_withdrawn = signals.signal("savings.withdrawn")
interest_accrued = signals.signal("savings.interest_accrued")

# Shares
share_purchased = signals.signal("shares.purchased")
dividend_declared = signals.signal("shares.dividend_declared")

# Loans
loan_submitted = signals.signal("loan.submitted")
loan_approved = signals.signal("loan.approved")
loan_disbursed = signals.signal("loan.disbursed")
loan_repaid = signals.signal("loan.repaid")
loan_closed = signals.signal("loan.closed")
loan_written_off = signals.signal("loan.written_off")

# Payments
payment_received = signals.signal("payment.received")
payment_failed = signals.signal("payment.failed")

# Group
cycle_created = signals.signal("group.cycle.created")
cycle_closed = signals.signal("group.cycle.closed")
meeting_closed = signals.signal("group.meeting.closed")
shareout_finalized = signals.signal("group.shareout.finalized")

# ---------------------------------------------------------------------------
# Tenant lifecycle
#
# Payloads (all optional; use `**kwargs` in subscribers):
#
#   tenant.provisioned  -> tenant, admin_email, actor_id, source
#   tenant.suspended    -> tenant, reason, by
#   tenant.activated    -> tenant, by
#   tenant.exited       -> tenant, reason, by
#
# `by` is the actor's user id (may be None for system-initiated actions).
# The platform admin console publishes these; see
# app/platform/admin/services/admin_service.py.
# ---------------------------------------------------------------------------
tenant_provisioned = signals.signal("tenant.provisioned")
tenant_suspended = signals.signal("tenant.suspended")
tenant_activated = signals.signal("tenant.activated")
tenant_exited = signals.signal("tenant.exited")

# Auth
user_logged_in = signals.signal("auth.login")
user_login_failed = signals.signal("auth.login_failed")
