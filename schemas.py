"""Pydantic schemas for ClinicQueue API requests and real-time payloads."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def normalize_phone_10(value: str | None, required: bool = False) -> str | None:
    """Normalize a WhatsApp phone input to 10 digits or raise a clear ValueError."""
    if value is None:
        if required:
            raise ValueError("Please enter a 10-digit WhatsApp phone number.")
        return None
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise ValueError("Please enter a 10-digit WhatsApp phone number.")
        return None

    digits = re.sub(r"\D", "", cleaned)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    if len(digits) != 10:
        raise ValueError("Phone number must be exactly 10 digits (e.g., 9876543210).")
    return digits


class BookingCreate(BaseModel):
    """Patient online self-booking payload (/book/{clinic_slug})."""

    patient_name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=10, max_length=20)

    @field_validator("patient_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        name = " ".join(v.strip().split())
        if not name:
            raise ValueError("Patient name cannot be blank.")
        return name

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str) -> str:
        normalized = normalize_phone_10(v, required=True)
        assert normalized is not None
        return normalized


class WalkInCreate(BaseModel):
    """Receptionist quick walk-in payload (phone optional)."""

    patient_name: str = Field(..., min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20)

    @field_validator("patient_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        name = " ".join(v.strip().split())
        if not name:
            raise ValueError("Patient name cannot be blank.")
        return name

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str | None) -> str | None:
        return normalize_phone_10(v, required=False)


class ClinicStatusUpdate(BaseModel):
    """Payload to transition clinic status between OPEN, PAUSED, and CLOSED."""

    status: Literal["OPEN", "PAUSED", "CLOSED"]
    pause_reason: str | None = Field(default=None, max_length=200)

    @field_validator("pause_reason")
    @classmethod
    def clean_reason(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class ClinicSummary(BaseModel):
    """Public clinic summary rendered on discovery, booking, and admin screens."""

    id: int
    slug: str
    name: str
    doctor_name: str
    specialty: str
    address: str
    phone: str | None
    status: str
    pause_reason: str | None
    avg_consult_mins: float
    current_token_number: int | None
    current_token_id: str | None
    current_patient_name: str | None
    total_waiting: int
    est_wait_mins_new_booking: int


class QueueTokenOut(BaseModel):
    """Serialized patient token with computed position and wait metrics."""

    id: int
    token_id: str
    token_number: int
    queue_position: int
    patient_name: str
    phone: str | None
    source: str
    status: str
    notified_25m: bool
    patients_ahead: int | None
    est_wait_mins: int | None
    track_url: str
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    held_at: datetime | None


class NotificationLogOut(BaseModel):
    """Serialized notification log entry for the live alerts drawer."""

    id: int
    token_id: str | None
    token_number: int | None
    patient_name: str
    recipient_phone: str
    channel: str
    event_type: str
    message: str
    provider: str
    status: str
    provider_response: str | None
    created_at: datetime


class ClinicStateResponse(BaseModel):
    """Full live clinic snapshot sent to admin dashboard and WebSocket listeners."""

    clinic: ClinicSummary
    tokens: list[QueueTokenOut]
    notifications: list[NotificationLogOut]
    counts: dict[str, int]
    last_action: dict | None = None


class TrackerStateResponse(BaseModel):
    """Patient-focused live tracker snapshot (/track/{token_id})."""

    clinic: ClinicSummary
    token: QueueTokenOut
    banner_type: str
    banner_title: str
    banner_subtitle: str
    can_cancel: bool
