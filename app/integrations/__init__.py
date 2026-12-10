"""Integration interfaces for external providers.

Each subpackage defines an abstract base class that a specific
provider implements. No implementations land until the phase that
needs them:

  - `mobile_money`    — Phase 7 (MTN MoMo, Airtel Money)
  - `id_verification` — Phase 8 (NIRA production call)
  - `bank_statements` — Phase 5 (bank CSV formats)

See ADR-0039 D6-D8. The interfaces are deliberately minimal: no
registry, no loader, no configuration. When a second
implementation of an interface appears, a follow-up ADR may add
one.
"""
