"""Africa's Talking HTTP adapter for SMS delivery (ADR-0049, Phase 7.2).

Thin wrapper around AT's REST API. The adapter's only job:
  - make the HTTP call
  - parse AT's response into GatewayResponse
  - never log the phone number or API key

Retry, deduplication, opt-in, quota - all of that lives in SmsService.
The adapter is deliberately dumb so it can be swapped for Twilio/Vonage
without touching the pipeline.

When credentials are absent (dev / test), send() returns a structured
failure without touching the network. Tests additionally patch
requests.request (the egress wrapper's terminal call), so the adapter
logic itself is exercised.
"""

from dataclasses import dataclass

import requests
from flask import current_app

from app.core.egress import post as egress_post

AT_ENDPOINT = "https://api.africastalking.com/version1/messaging"


@dataclass
class GatewayResponse:
    """Normalized response from a gateway. Not provider-specific."""

    ok: bool
    message_id: str | None = None
    http_status: int | None = None
    raw_response: dict | None = None
    error_message: str | None = None


class AfricaTalkingAdapter:
    """SMS gateway adapter for Africa's Talking.

    Config keys (app.config):
        AFRICASTALKING_USERNAME
        AFRICASTALKING_API_KEY
        AFRICASTALKING_SENDER    (optional; AT default if absent)
    """

    def __init__(self):
        self._username = current_app.config.get("AFRICASTALKING_USERNAME")
        self._api_key = current_app.config.get("AFRICASTALKING_API_KEY")
        self._sender = current_app.config.get("AFRICASTALKING_SENDER")

    def is_configured(self) -> bool:
        return bool(self._username and self._api_key)

    def send(self, to_phone: str, message: str) -> GatewayResponse:
        if not self.is_configured():
            return GatewayResponse(
                ok=False,
                error_message="gateway_not_configured",
            )

        payload = {
            "username": self._username,
            "to": to_phone,
            "message": message,
        }
        if self._sender:
            payload["from"] = self._sender

        try:
            r = egress_post(
                AT_ENDPOINT,
                headers={
                    "apiKey": self._api_key,
                    "Accept": "application/json",
                },
                data=payload,
                timeout=10,
            )
        except requests.exceptions.RequestException as exc:
            # Log exception type only - never the message (may contain URL
            # with key fragments) and never the payload (contains phone).
            current_app.logger.warning(
                "africastalking: request failed (%s)",
                type(exc).__name__,
            )
            return GatewayResponse(
                ok=False,
                error_message=f"http_error:{type(exc).__name__}",
            )

        if r.status_code >= 500:
            return GatewayResponse(
                ok=False,
                http_status=r.status_code,
                error_message=f"server_error:{r.status_code}",
            )
        if r.status_code >= 400:
            return GatewayResponse(
                ok=False,
                http_status=r.status_code,
                error_message=f"client_error:{r.status_code}",
            )

        try:
            data = r.json()
        except ValueError:
            return GatewayResponse(
                ok=False,
                http_status=r.status_code,
                error_message="invalid_json",
            )

        recipients = (data.get("SMSMessageData") or {}).get("Recipients") or []
        if not recipients:
            return GatewayResponse(
                ok=False,
                http_status=r.status_code,
                raw_response=data,
                error_message="no_recipients",
            )

        first = recipients[0]
        if first.get("status") != "Success":
            return GatewayResponse(
                ok=False,
                http_status=r.status_code,
                raw_response=data,
                error_message=first.get("status") or "unknown_status",
            )

        return GatewayResponse(
            ok=True,
            message_id=first.get("messageId"),
            http_status=r.status_code,
            raw_response=data,
        )
