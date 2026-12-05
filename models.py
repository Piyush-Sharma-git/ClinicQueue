"""SQLAlchemy ORM models for clinics, queue tokens, and notification logs."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def utcnow() -> datetime:
    """Return a naive UTC timestamp consistently stored across SQLite/Postgres."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Clinic(Base):
    """Represents a local clinic with its rolling consultation duration model."""

    __tablename__ = "clinics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    doctor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    specialty: Mapped[str] = mapped_column(String(120), nullable=False, default="General Physician")
    address: Mapped[str] = mapped_column(String(255), nullable=False, default="Ground Floor, Main Market")
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN")
    pause_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    avg_consult_mins: Mapped[float] = mapped_column(Float, nullable=False, default=7.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    tokens: Mapped[list[QueueToken]] = relationship(
        "QueueToken",
        back_populates="clinic",
        cascade="all, delete-orphan",
        order_by="QueueToken.queue_position",
    )
    notifications: Mapped[list[NotificationLog]] = relationship(
        "NotificationLog",
        back_populates="clinic",
        cascade="all, delete-orphan",
        order_by="NotificationLog.created_at.desc()",
    )


class QueueToken(Base):
    """Represents an individual patient token inside a clinic's queue."""

    __tablename__ = "queue_tokens"
    __table_args__ = (UniqueConstraint("clinic_id", "token_number", name="uq_clinic_token_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    clinic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clinics.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_number: Mapped[int] = mapped_column(Integer, nullable=False)
    queue_position: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    patient_name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="ONLINE")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="WAITING", index=True)
    notified_25m: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    held_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    clinic: Mapped[Clinic] = relationship("Clinic", back_populates="tokens")


class NotificationLog(Base):
    """Stores outbound WhatsApp/SMS notifications for auditing and UI testing."""

    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clinic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clinics.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    token_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    patient_name: Mapped[str] = mapped_column(String(120), nullable=False)
    recipient_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="WHATSAPP")
    event_type: Mapped[str] = mapped_column(String(30), nullable=False, default="ALERT_25M")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="mock")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="SENT")
    provider_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)

    clinic: Mapped[Clinic] = relationship("Clinic", back_populates="notifications")
