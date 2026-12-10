"""Anomaly rule modules (ADR-0052 D8).

Rule modules are imported here so their @register_rule decorators run at
package-import time. `app/__init__.py:_import_models` imports this package
at boot, so _RULES is populated before any request or task runs.

Adding a new rule module: add one import line below. The registry
(registry.py) is populated as a side effect of the import.
"""

# ADR-0055: egress-category rules; registered at import.
from . import (  # noqa: F401
    access_rules,
    data_rules,
    egress_rules,
    system_rules,
    transaction_rules,
)
