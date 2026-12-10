"""NIRA client stub (ADR-0021 §D3, wired for real in Phase 8).

The National Identification and Registration Authority (NIRA)
provides an existence check for a Uganda NIN: given a NIN and a
name, it confirms (or denies) that the NIN belongs to a living
person with that name.

Phase 2 does not call it. The interface is frozen here so that
Phase 8 can replace the body of ``verify`` with a real HTTP call
without changing any caller.

Result statuses
---------------
  - ``"verified"``     — NIRA confirmed the NIN exists and matches.
  - ``"failed"``       — NIRA denied the match.
  - ``"unavailable"``  — no answer. Either the integration is not
                         wired (Phase 2) or the network failed.

These values match the ``CHECK`` constraint on
``members.nira_verification_status`` (ADR-0021 §D4), so the result
of this client can be written straight into the member row.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NiraResult:
    status: str
    verified_name: str | None = None
    reason: str | None = None


class NiraError(Exception):
    """Base for NIRA client errors. Never raised by the stub."""


def verify(nin: str, full_name: str) -> NiraResult:
    """Check a NIN against NIRA.

    Phase 2 body: always ``unavailable``. The signature matches the
    eventual real client. Phase 8 replaces the body with an HTTP
    call to the NIRA verification API and maps network errors to
    ``unavailable``.
    """
    # Phase 8:
    #   resp = _http_post("/verify", {"nin": nin, "name": full_name})
    #   if resp.status_code == 200:
    #       return NiraResult(status="verified",
    #                         verified_name=resp.json()["name"])
    #   if resp.status_code == 404:
    #       return NiraResult(status="failed",
    #                         reason="not_found")
    #   return NiraResult(status="unavailable",
    #                     reason=f"http_{resp.status_code}")
    return NiraResult(
        status="unavailable",
        reason="nira_integration_not_enabled",
    )
