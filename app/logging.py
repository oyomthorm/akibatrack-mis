"""Compatibility shim. Implementation moved to sacco_mis_core.logging in Phase C (s134)."""

from sacco_mis_core.logging import JsonFormatter, configure_logging

__all__ = ["JsonFormatter", "configure_logging"]
