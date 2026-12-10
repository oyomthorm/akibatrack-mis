"""
Platform — Admin.

The SaaS operator console: tenant lifecycle, plan changes, platform
staff management, and consent-based impersonation.

Introduced in Phase 1 Part 4. See ADR-0017 for the role split.
"""

from .blueprint import bp

__all__ = ["bp"]
