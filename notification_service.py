"""Notification delivery service with logger-based mock output and reusable HTTP webhook clients.

Defaults to `MockNotificationProvider` for immediate local testing (logs formatted alerts
through Python's logging system and saves every record in `notification_logs` for the Admin UI drawer).
Set `NOTIFICATION_PROVIDER=twilio` or `NOTIFICATION_PROVIDER=aisensy` with credentials to
enable live outbound WhatsApp webhooks without changing queue logic.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy.orm import Session

from models import NotificationLog

logger = logging.getLogger("clinicqueue.notifications")

_http_client: httpx.Client | None = None


def get_http_client() -> httpx.Client:
    """Return a lazily initialized shared `httpx.Client` for outbound webhooks."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.Client(timeout=8.0)
    return _http_client


def close_http_client() -> None:
    """Close the shared `httpx.Client` cleanly on application shutdown."""
    global _http_client
    if _http_client is not None and not _http_client.is_closed:
        _http_client.close()
    _http_client = None


@dataclass
class DeliveryResult:
    """Outcome from an outbound WhatsApp/SMS provider."""

    provider: str
    status: str
    response_detail: str


class NotificationProvider(Protocol):
    """Adapter contract for WhatsApp/SMS providers."""

    name: str

    def send(self, phone: str, message: str, *, patient_name: str, event_type: str) -> DeliveryResult:
        """Deliver a message to a 10-digit Indian/local or E.164 phone number."""


def _format_e164(phone: str, default_country_code: str | None = None) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    cc = (default_country_code or os.getenv("DEFAULT_COUNTRY_CODE", "+91")).strip()
    if not cc.startswith("+"):
        cc = f"+{cc}"
    if len(digits) == 10:
        return f"{cc}{digits}"
    return f"+{digits}"


class MockNotificationProvider:
    """Logs formatted WhatsApp alerts via Python logger for zero-config MVP verification."""

    name = "mock"

    def send(self, phone: str, message: str, *, patient_name: str, event_type: str) -> DeliveryResult:
        mock_sid = f"MOCK-WA-{uuid.uuid4().hex[:10].upper()}"
        e164 = _format_e164(phone)
        logger.info(
            "\n"
            "========================================================================\n"
            " [ClinicQueue WhatsApp Alert] | Event: %s | ID: %s\n"
            " To: %s (%s)\n"
            "------------------------------------------------------------------------\n"
            " %s\n"
            "========================================================================",
            event_type,
            mock_sid,
            patient_name,
            e164,
            message,
        )
        return DeliveryResult(
            provider=self.name,
            status="SENT",
            response_detail=json.dumps({"sid": mock_sid, "to": e164, "mode": "console_mock"}),
        )


class TwilioWhatsAppProvider:
    """Production-ready Twilio Programmable Messaging (WhatsApp) adapter."""

    name = "twilio"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        self.from_number = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886").strip()
        self._client = client

    def send(self, phone: str, message: str, *, patient_name: str, event_type: str) -> DeliveryResult:
        if not self.account_sid or not self.auth_token:
            logger.warning("Twilio credentials missing; falling back to mock logger.")
            return MockNotificationProvider().send(
                phone, message, patient_name=patient_name, event_type=event_type
            )

        to_whatsapp = f"whatsapp:{_format_e164(phone)}"
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json"
        client = self._client or get_http_client()
        try:
            resp = client.post(
                url,
                auth=(self.account_sid, self.auth_token),
                data={"From": self.from_number, "To": to_whatsapp, "Body": message},
            )
            if resp.status_code in (200, 201):
                return DeliveryResult(provider=self.name, status="SENT", response_detail=resp.text[:500])
            return DeliveryResult(
                provider=self.name,
                status="FAILED",
                response_detail=f"HTTP {resp.status_code}: {resp.text[:400]}",
            )
        except Exception as exc:
            logger.exception("Twilio WhatsApp delivery failed")
            return DeliveryResult(provider=self.name, status="FAILED", response_detail=str(exc))


class AiSensyWhatsAppProvider:
    """Production-ready AiSensy WhatsApp Campaign Webhook adapter."""

    name = "aisensy"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.api_key = os.getenv("AISENSY_API_KEY", "").strip()
        self.campaign_name = os.getenv("AISENSY_CAMPAIGN_NAME", "clinicqueue_turn_alert").strip()
        self.endpoint = os.getenv(
            "AISENSY_ENDPOINT", "https://backend.aisensy.com/campaign/t1/api/v2"
        ).strip()
        self._client = client

    def send(self, phone: str, message: str, *, patient_name: str, event_type: str) -> DeliveryResult:
        if not self.api_key:
            logger.warning("AiSensy API key missing; falling back to mock logger.")
            return MockNotificationProvider().send(
                phone, message, patient_name=patient_name, event_type=event_type
            )

        payload = {
            "apiKey": self.api_key,
            "campaignName": self.campaign_name,
            "destination": _format_e164(phone).lstrip("+"),
            "userName": patient_name,
            "templateParams": [patient_name, message],
            "source": "ClinicQueue",
        }
        client = self._client or get_http_client()
        try:
            resp = client.post(self.endpoint, json=payload)
            if resp.status_code in (200, 201, 202):
                return DeliveryResult(provider=self.name, status="SENT", response_detail=resp.text[:500])
            return DeliveryResult(
                provider=self.name,
                status="FAILED",
                response_detail=f"HTTP {resp.status_code}: {resp.text[:400]}",
            )
        except Exception as exc:
            logger.exception("AiSensy WhatsApp delivery failed")
            return DeliveryResult(provider=self.name, status="FAILED", response_detail=str(exc))


def get_notification_provider() -> NotificationProvider:
    """Instantiate the configured notification provider from `NOTIFICATION_PROVIDER`."""
    provider_name = os.getenv("NOTIFICATION_PROVIDER", "mock").strip().lower()
    if provider_name == "twilio":
        return TwilioWhatsAppProvider()
    if provider_name == "aisensy":
        return AiSensyWhatsAppProvider()
    return MockNotificationProvider()


def send_whatsapp_alert(
    db: Session,
    *,
    clinic_id: int,
    token_id: str | None,
    token_number: int | None,
    patient_name: str,
    phone: str,
    message: str,
    event_type: str = "ALERT_25M",
    channel: str = "WHATSAPP",
) -> NotificationLog:
    """Dispatch a WhatsApp/SMS alert via the active provider and persist the log entry."""
    provider = get_notification_provider()
    result = provider.send(phone, message, patient_name=patient_name, event_type=event_type)

    log_entry = NotificationLog(
        clinic_id=clinic_id,
        token_id=token_id,
        token_number=token_number,
        patient_name=patient_name,
        recipient_phone=phone,
        channel=channel,
        event_type=event_type,
        message=message,
        provider=result.provider,
        status=result.status,
        provider_response=result.response_detail,
    )
    db.add(log_entry)
    db.flush()
    return log_entry
