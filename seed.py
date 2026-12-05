"""Startup seed helper for demo clinic (`sharma-clinic`) and sample patients."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from models import Clinic, NotificationLog, QueueToken, utcnow


def _populate_demo_clinic(db: Session, clinic: Clinic, base_url: str = "http://localhost:8000") -> None:
    now = utcnow()
    clean_base = base_url.rstrip("/")

    sample_patients = [
        {
            "token_id": "sharma-t1",
            "token_number": 1,
            "queue_position": 1,
            "patient_name": "Aarav Mehta",
            "phone": "9876543210",
            "source": "ONLINE",
            "status": "IN_CONSULTATION",
            "notified_25m": True,
            "created_at": now - timedelta(minutes=42),
            "started_at": now - timedelta(minutes=6),
        },
        {
            "token_id": "sharma-t2",
            "token_number": 2,
            "queue_position": 2,
            "patient_name": "Priya Nair",
            "phone": "9811223344",
            "source": "ONLINE",
            "status": "WAITING",
            "notified_25m": True,
            "created_at": now - timedelta(minutes=38),
            "started_at": None,
        },
        {
            "token_id": "sharma-t3",
            "token_number": 3,
            "queue_position": 3,
            "patient_name": "Rohan Kulkarni",
            "phone": "9822334455",
            "source": "WALKIN",
            "status": "WAITING",
            "notified_25m": True,
            "created_at": now - timedelta(minutes=31),
            "started_at": None,
        },
        {
            "token_id": "sharma-t4",
            "token_number": 4,
            "queue_position": 4,
            "patient_name": "Sunita Verma",
            "phone": "9833445566",
            "source": "ONLINE",
            "status": "WAITING",
            "notified_25m": True,
            "created_at": now - timedelta(minutes=24),
            "started_at": None,
        },
        {
            "token_id": "sharma-t5",
            "token_number": 5,
            "queue_position": 5,
            "patient_name": "Kabir Malhotra",
            "phone": "9844556677",
            "source": "ONLINE",
            "status": "WAITING",
            "notified_25m": True,
            "created_at": now - timedelta(minutes=16),
            "started_at": None,
        },
        {
            "token_id": "sharma-t6",
            "token_number": 6,
            "queue_position": 6,
            "patient_name": "Ananya Iyer",
            "phone": "9855667788",
            "source": "ONLINE",
            "status": "WAITING",
            "notified_25m": False,
            "created_at": now - timedelta(minutes=9),
            "started_at": None,
        },
    ]

    for row in sample_patients:
        db.add(QueueToken(clinic_id=clinic.id, **row))

    sample_logs = [
        NotificationLog(
            clinic_id=clinic.id,
            token_id="sharma-t5",
            token_number=5,
            patient_name="Kabir Malhotra",
            recipient_phone="9844556677",
            channel="WHATSAPP",
            event_type="ALERT_25M",
            message=(
                f"Hi Kabir Malhotra, Token #5 at {clinic.name} is coming up in ~21 mins "
                f"(Currently serving #1). Please head to the clinic now. "
                f"Track live: {clean_base}/track/sharma-t5"
            ),
            provider="mock",
            status="SENT",
            provider_response='{"sid": "MOCK-WA-SEED005", "mode": "console_mock"}',
            created_at=now - timedelta(minutes=4),
        ),
        NotificationLog(
            clinic_id=clinic.id,
            token_id="sharma-t6",
            token_number=6,
            patient_name="Ananya Iyer",
            recipient_phone="9855667788",
            channel="WHATSAPP",
            event_type="BOOKING_CONFIRM",
            message=(
                f"Hi Ananya Iyer, Token #6 at {clinic.name} is confirmed! "
                f"Patients ahead: 4 (~28 mins est. wait). "
                f"Track live: {clean_base}/track/sharma-t6"
            ),
            provider="mock",
            status="SENT",
            provider_response='{"sid": "MOCK-WA-SEED006", "mode": "console_mock"}',
            created_at=now - timedelta(minutes=9),
        ),
    ]
    for log in sample_logs:
        db.add(log)


def ensure_seed_data(db: Session) -> None:
    """Create the default demo clinic and 6 sample patients if the database is empty."""
    existing = db.query(Clinic).count()
    if existing > 0:
        return

    clinic = Clinic(
        slug="sharma-clinic",
        name="Sharma Health Clinic",
        doctor_name="Dr. R.K. Sharma",
        specialty="MD General Medicine & Family Care",
        address="18-B, Sector 14 Main Market, Near City Pharmacy",
        phone="9810011223",
        status="OPEN",
        pause_reason=None,
        avg_consult_mins=7.0,
    )
    db.add(clinic)
    db.flush()
    _populate_demo_clinic(db, clinic)
    db.commit()


def reset_demo_clinic(db: Session, slug: str = "sharma-clinic", base_url: str = "") -> Clinic:
    """Reset the demo clinic back to its initial 6-patient seeded state."""
    clinic = db.query(Clinic).filter(Clinic.slug == slug).first()
    if not clinic:
        clinic = Clinic(
            slug=slug,
            name="Sharma Health Clinic",
            doctor_name="Dr. R.K. Sharma",
            specialty="MD General Medicine & Family Care",
            address="18-B, Sector 14 Main Market, Near City Pharmacy",
            phone="9810011223",
        )
        db.add(clinic)
        db.flush()

    db.query(QueueToken).filter(QueueToken.clinic_id == clinic.id).delete()
    db.query(NotificationLog).filter(NotificationLog.clinic_id == clinic.id).delete()

    clinic.status = "OPEN"
    clinic.pause_reason = None
    clinic.avg_consult_mins = 7.0
    db.flush()

    _populate_demo_clinic(db, clinic, base_url=base_url or "http://localhost:8000")
    db.commit()
    db.refresh(clinic)
    return clinic
