"""ID verification interface.

Implementations land in Phase 8 (NIRA production call). The Phase 2
stub in the members module is not an implementation of this
interface; it is a placeholder that performs a format check only.

See ADR-0039 D6-D8.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class VerificationResult:
    """The result of asking a verifier whether an ID is real.

    `verified` is the caller's decision. `status` is the reason.
    `reason` is a short machine-readable code (e.g.
    `"mismatch"`, `"not_found"`, `"expired"`). `name_matched` is
    the name the verifier returned, for the caller to record when
    it differs from the name on file.
    """

    verified: bool
    status: str  # "verified" | "failed" | "unavailable"
    reason: str | None = None
    name_matched: str | None = None


class IDVerifier(ABC):
    """A provider of identity verification.

    `id_type` is a short code (`"nin"`, `"passport"`, `"dl"`)
    that lets one verifier serve multiple ID types if its provider
    supports them.
    """

    @abstractmethod
    def verify(
        self,
        *,
        id_type: str,
        id_value: str,
        full_name: str | None = None,
    ) -> VerificationResult:
        """Verify an ID.

        When `full_name` is supplied, the verifier may also check
        that the name matches. When it is `None`, the verifier
        reports existence only.

        Never raises on a "not found" or "mismatch" result; those
        are returned as `VerificationResult`. Raises only on a
        provider-level failure the caller cannot act on (network
        error, auth failure).
        """

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"
