"""Core queue management, EMA consultation estimation, and 25-minute smart alerts."""

from __future__ import annotations

import secrets
from typing import Iterable

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Clinic, NotificationLog, QueueToken, utcnow
from notification_service import send_whatsapp_alert
from schemas import (
    ClinicStateResponse,
    ClinicSummary,
    NotificationLogOut,
    QueueTokenOut,
    TrackerStateResponse,
)

MIN_VALID_CONSULT_MINS = 1.0
MAX_VALID_CONSULT_MINS = 45.0
EMA_PREV_WEIGHT = 0.7
EMA_CURR_WEIGHT = 0.3
SMART_ALERT_THRESHOLD_MINS = 25


def generate_token_id() -> str:
    """Create a short, URL-safe unguessable token identifier for /track/{token_id}."""
    return f"cq-{secrets.token_hex(4)}"


def build_track_url(base_url: str, token_id: str) -> str:
    """Construct an absolute tracking URL for WhatsApp messages and sharing."""
    clean_base = base_url.rstrip("/")
    return f"{clean_base}/track/{token_id}" if clean_base else f"/track/{token_id}"


def get_clinic_by_slug(db: Session, slug: str) -> Clinic | None:
    """Fetch a clinic by its unique URL slug."""
    return db.query(Clinic).filter(Clinic.slug == slug).first()


def get_clinic_or_404(db: Session, slug: str) -> Clinic:
    """Fetch a clinic by slug or raise HTTP 404."""
    clinic = get_clinic_by_slug(db, slug)
    if not clinic:
        raise HTTPException(status_code=404, detail=f"Clinic '{slug}' not found.")
    return clinic


def get_token_or_404(db: Session, token_id: str) -> QueueToken:
    """Fetch a queue token by its public token_id or raise HTTP 404."""
    token = db.query(QueueToken).filter(QueueToken.token_id == token_id).first()
    if not token:
        raise HTTPException(status_code=404, detail=f"Token '{token_id}' not found.")
    return token


def _require_clinic_open(
    clinic: Clinic,
    action_label: str,
    *,
    allow_paused: bool = False,
) -> None:
    """Ensure the clinic status permits the requested queue operation."""
    if clinic.status == "CLOSED":
        raise HTTPException(
            status_code=400,
            detail=f"Clinic is currently closed and cannot {action_label}.",
        )
    if clinic.status == "PAUSED" and not allow_paused:
        raise HTTPException(
            status_code=400,
            detail=f"Queue is currently paused. Resume the queue before you {action_label}.",
        )


def _ordered_clinic_tokens(db: Session, clinic_id: int) -> list[QueueToken]:
    return (
        db.query(QueueToken)
        .filter(QueueToken.clinic_id == clinic_id)
        .order_by(QueueToken.queue_position.asc(), QueueToken.id.asc())
        .all()
    )


def compute_waiting_metrics(
    tokens: Iterable[QueueToken], avg_consult_mins: float
) -> dict[int, tuple[int, int]]:
    """Compute (patients_ahead, est_wait_mins) for each active WAITING token in a single pass.

    Wait Time Formula:
    - Order active WAITING tokens by `(queue_position, id)`.
    - `patients_ahead` equals the zero-based position index in the active waiting list.
    - `est_wait_mins = round(patients_ahead * avg_consult_mins)`
    """
    waiting = sorted(
        (t for t in tokens if t.status == "WAITING"),
        key=lambda t: (t.queue_position, t.id),
    )
    metrics: dict[int, tuple[int, int]] = {}
    for patients_ahead, token in enumerate(waiting):
        est_wait_mins = round(patients_ahead * avg_consult_mins)
        metrics[token.id] = (patients_ahead, est_wait_mins)
    return metrics


def _get_current_and_last_completed(
    tokens: list[QueueToken],
) -> tuple[QueueToken | None, QueueToken | None]:
    in_consult = next((t for t in tokens if t.status == "IN_CONSULTATION"), None)
    completed = [t for t in tokens if t.status == "COMPLETED"]
    last_completed = max(completed, key=lambda t: t.token_number) if completed else None
    return in_consult, last_completed


def serialize_token(
    token: QueueToken,
    metrics: dict[int, tuple[int, int]],
    base_url: str,
) -> QueueTokenOut:
    """Serialize a QueueToken ORM object with computed position and wait metrics."""
    ahead, est_wait = metrics.get(token.id, (None, None))
    if token.status == "IN_CONSULTATION":
        ahead = 0
        est_wait = 0
    return QueueTokenOut(
        id=token.id,
        token_id=token.token_id,
        token_number=token.token_number,
        queue_position=token.queue_position,
        patient_name=token.patient_name,
        phone=token.phone,
        source=token.source,
        status=token.status,
        notified_25m=token.notified_25m,
        patients_ahead=ahead,
        est_wait_mins=est_wait,
        track_url=build_track_url(base_url, token.token_id),
        created_at=token.created_at,
        started_at=token.started_at,
        ended_at=token.ended_at,
        held_at=token.held_at,
    )


def build_clinic_summary(
    clinic: Clinic, tokens: list[QueueToken]
) -> ClinicSummary:
    """Build ClinicSummary metrics from ordered clinic tokens."""
    in_consult, _ = _get_current_and_last_completed(tokens)
    waiting_count = sum(1 for t in tokens if t.status == "WAITING")
    return ClinicSummary(
        id=clinic.id,
        slug=clinic.slug,
        name=clinic.name,
        doctor_name=clinic.doctor_name,
        specialty=clinic.specialty,
        address=clinic.address,
        phone=clinic.phone,
        status=clinic.status,
        pause_reason=clinic.pause_reason,
        avg_consult_mins=round(clinic.avg_consult_mins, 2),
        current_token_number=in_consult.token_number if in_consult else None,
        current_token_id=in_consult.token_id if in_consult else None,
        current_patient_name=in_consult.patient_name if in_consult else None,
        total_waiting=waiting_count,
        est_wait_mins_new_booking=round(waiting_count * clinic.avg_consult_mins),
    )


def build_clinic_state(
    db: Session,
    clinic: Clinic,
    *,
    base_url: str,
    last_action: dict | None = None,
    preloaded_tokens: list[QueueToken] | None = None,
) -> ClinicStateResponse:
    """Build full clinic dashboard state including queue metrics and recent alerts."""
    tokens = preloaded_tokens if preloaded_tokens is not None else _ordered_clinic_tokens(db, clinic.id)
    metrics = compute_waiting_metrics(tokens, clinic.avg_consult_mins)
    summary = build_clinic_summary(clinic, tokens)

    counts = {
        "WAITING": sum(1 for t in tokens if t.status == "WAITING"),
        "IN_CONSULTATION": sum(1 for t in tokens if t.status == "IN_CONSULTATION"),
        "HELD": sum(1 for t in tokens if t.status == "HELD"),
        "COMPLETED": sum(1 for t in tokens if t.status == "COMPLETED"),
        "CANCELLED": sum(1 for t in tokens if t.status == "CANCELLED"),
    }

    logs = (
        db.query(NotificationLog)
        .filter(NotificationLog.clinic_id == clinic.id)
        .order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc())
        .limit(50)
        .all()
    )

    return ClinicStateResponse(
        clinic=summary,
        tokens=[serialize_token(t, metrics, base_url) for t in tokens],
        notifications=[
            NotificationLogOut(
                id=log.id,
                token_id=log.token_id,
                token_number=log.token_number,
                patient_name=log.patient_name,
                recipient_phone=log.recipient_phone,
                channel=log.channel,
                event_type=log.event_type,
                message=log.message,
                provider=log.provider,
                status=log.status,
                provider_response=log.provider_response,
                created_at=log.created_at,
            )
            for log in logs
        ],
        counts=counts,
        last_action=last_action,
    )


def build_tracker_state(
    db: Session,
    token: QueueToken,
    *,
    base_url: str,
    preloaded_tokens: list[QueueToken] | None = None,
    preloaded_metrics: dict[int, tuple[int, int]] | None = None,
    preloaded_summary: ClinicSummary | None = None,
) -> TrackerStateResponse:
    """Build patient live tracker payload with contextual status banner."""
    clinic = token.clinic
    tokens = preloaded_tokens if preloaded_tokens is not None else _ordered_clinic_tokens(db, clinic.id)
    metrics = (
        preloaded_metrics
        if preloaded_metrics is not None
        else compute_waiting_metrics(tokens, clinic.avg_consult_mins)
    )
    summary = preloaded_summary if preloaded_summary is not None else build_clinic_summary(clinic, tokens)
    token_out = serialize_token(token, metrics, base_url)

    ahead = token_out.patients_ahead or 0
    est_wait = token_out.est_wait_mins or 0

    if token.status == "IN_CONSULTATION":
        banner_type = "turn"
        banner_title = "It's Your Turn!"
        banner_subtitle = f"Please walk into the consultation room to see {clinic.doctor_name} now."
    elif token.status == "COMPLETED":
        banner_type = "completed"
        banner_title = "Consultation Completed"
        banner_subtitle = f"Thank you for visiting {clinic.name}."
    elif token.status == "CANCELLED":
        banner_type = "cancelled"
        banner_title = "Token Cancelled"
        banner_subtitle = "Your token was cancelled and your spot has been released."
    elif token.status == "HELD":
        banner_type = "held"
        banner_title = "Marked Absent (On Hold)"
        banner_subtitle = (
            "Your token is currently on hold. Please speak with reception to be re-inserted."
        )
    elif clinic.status == "PAUSED":
        banner_type = "paused"
        banner_title = "Doctor is on a short break / emergency pause"
        banner_subtitle = (
            f"Reason: {clinic.pause_reason}. Live updates will resume shortly."
            if clinic.pause_reason
            else "Queue updates are temporarily paused. Thank you for your patience."
        )
    elif clinic.status == "CLOSED":
        banner_type = "closed"
        banner_title = "Clinic is Closed"
        banner_subtitle = "Please contact clinic reception for next steps."
    elif ahead == 0:
        banner_type = "next"
        banner_title = "You're Next!"
        banner_subtitle = "Please be ready right outside the consultation room."
    elif token.notified_25m or est_wait <= SMART_ALERT_THRESHOLD_MINS:
        banner_type = "alert_25m"
        banner_title = f"Get Ready! Your turn is coming up in ~{est_wait} mins"
        banner_subtitle = "Please head to the clinic now — your consultation is approaching."
    else:
        banner_type = "waiting"
        banner_title = "You're in the Queue"
        banner_subtitle = (
            "No need to wait at the clinic yet — we'll send a WhatsApp alert around the 25-minute mark."
        )

    return TrackerStateResponse(
        clinic=summary,
        token=token_out,
        banner_type=banner_type,
        banner_title=banner_title,
        banner_subtitle=banner_subtitle,
        can_cancel=token.status in ("WAITING", "HELD"),
    )


def run_smart_alert_check(
    db: Session,
    clinic: Clinic,
    *,
    base_url: str,
) -> list[NotificationLog]:
    """Run the 20-30 minute smart alert check across all WAITING patients.

    Trigger rule:
    For any WAITING patient where `notified_25m == False` and `est_wait_mins <= 25`
    and `patients_ahead > 0`, trigger `send_whatsapp_alert(...)` and mark
    `notified_25m = True`.
    """
    if clinic.status != "OPEN":
        return []

    tokens = _ordered_clinic_tokens(db, clinic.id)
    metrics = compute_waiting_metrics(tokens, clinic.avg_consult_mins)
    in_consult, last_completed = _get_current_and_last_completed(tokens)
    current_token_num = (
        in_consult.token_number
        if in_consult
        else (last_completed.token_number if last_completed else 0)
    )

    triggered_logs: list[NotificationLog] = []
    for token in tokens:
        if token.status != "WAITING" or token.notified_25m:
            continue
        patients_ahead, est_wait_mins = metrics.get(token.id, (0, 0))
        if patients_ahead > 0 and est_wait_mins <= SMART_ALERT_THRESHOLD_MINS:
            track_url = build_track_url(base_url, token.token_id)
            message = (
                f"Hi {token.patient_name}, Token #{token.token_number} at {clinic.name} "
                f"is coming up in ~{est_wait_mins} mins "
                f"(Currently serving #{current_token_num}). "
                f"Please head to the clinic now. Track live: {track_url}"
            )
            if token.phone:
                log_entry = send_whatsapp_alert(
                    db,
                    clinic_id=clinic.id,
                    token_id=token.token_id,
                    token_number=token.token_number,
                    patient_name=token.patient_name,
                    phone=token.phone,
                    message=message,
                    event_type="ALERT_25M",
                )
                triggered_logs.append(log_entry)
            token.notified_25m = True

    if triggered_logs:
        db.flush()
    return triggered_logs


def create_patient_token(
    db: Session,
    clinic: Clinic,
    *,
    patient_name: str,
    phone: str | None,
    source: str,
    base_url: str,
) -> QueueToken:
    """Create the next sequential patient token for online booking or walk-in entry."""
    _require_clinic_open(clinic, "accept new queue entries", allow_paused=True)

    max_token_num, max_queue_pos = (
        db.query(
            func.coalesce(func.max(QueueToken.token_number), 0),
            func.coalesce(func.max(QueueToken.queue_position), 0),
        )
        .filter(QueueToken.clinic_id == clinic.id)
        .one()
    )

    token = QueueToken(
        token_id=generate_token_id(),
        clinic_id=clinic.id,
        token_number=int(max_token_num) + 1,
        queue_position=int(max_queue_pos) + 1,
        patient_name=patient_name,
        phone=phone,
        source=source,
        status="WAITING",
        notified_25m=False,
    )
    db.add(token)
    db.flush()

    tokens = _ordered_clinic_tokens(db, clinic.id)
    metrics = compute_waiting_metrics(tokens, clinic.avg_consult_mins)
    patients_ahead, est_wait_mins = metrics.get(token.id, (0, 0))

    if token.phone:
        track_url = build_track_url(base_url, token.token_id)
        confirm_msg = (
            f"Hi {token.patient_name}, your Token #{token.token_number} at {clinic.name} "
            f"is confirmed! Patients ahead: {patients_ahead} (~{est_wait_mins} mins est. wait). "
            f"Track live: {track_url}"
        )
        send_whatsapp_alert(
            db,
            clinic_id=clinic.id,
            token_id=token.token_id,
            token_number=token.token_number,
            patient_name=token.patient_name,
            phone=token.phone,
            message=confirm_msg,
            event_type="BOOKING_CONFIRM",
        )

    db.commit()
    db.refresh(token)
    return token


def advance_next_patient(
    db: Session,
    clinic: Clinic,
    *,
    base_url: str,
) -> dict:
    """Complete current consultation, update EMA consult duration, call next, and check 25m alerts."""
    _require_clinic_open(clinic, "call the next patient")

    now = utcnow()
    tokens = _ordered_clinic_tokens(db, clinic.id)
    current = next((t for t in tokens if t.status == "IN_CONSULTATION"), None)

    actual_duration: float | None = None
    ema_updated = False
    completed_token_num: int | None = None

    if current:
        current.status = "COMPLETED"
        current.ended_at = now
        completed_token_num = current.token_number
        if current.started_at:
            actual_duration = (now - current.started_at).total_seconds() / 60.0
            if MIN_VALID_CONSULT_MINS <= actual_duration <= MAX_VALID_CONSULT_MINS:
                clinic.avg_consult_mins = (
                    EMA_PREV_WEIGHT * clinic.avg_consult_mins
                ) + (EMA_CURR_WEIGHT * actual_duration)
                ema_updated = True

    next_patient = next((t for t in tokens if t.status == "WAITING"), None)
    called_token_num: int | None = None
    if next_patient:
        next_patient.status = "IN_CONSULTATION"
        next_patient.started_at = now
        called_token_num = next_patient.token_number

    db.flush()
    alerts = run_smart_alert_check(db, clinic, base_url=base_url)
    db.commit()

    return {
        "action": "NEXT_PATIENT",
        "completed_token": completed_token_num,
        "called_token": called_token_num,
        "actual_duration_mins": round(actual_duration, 2) if actual_duration is not None else None,
        "ema_updated": ema_updated,
        "avg_consult_mins": round(clinic.avg_consult_mins, 2),
        "alerts_triggered": len(alerts),
    }


def _promote_next_if_open(tokens: list[QueueToken], clinic: Clinic, now) -> int | None:
    if clinic.status != "OPEN":
        return None
    next_waiting = next((t for t in tokens if t.status == "WAITING"), None)
    if not next_waiting:
        return None
    next_waiting.status = "IN_CONSULTATION"
    next_waiting.started_at = now
    return next_waiting.token_number


def hold_patient_token(
    db: Session,
    clinic: Clinic,
    token: QueueToken,
    *,
    base_url: str,
) -> dict:
    """Mark an active or waiting patient as HELD (absent/no-show)."""
    if token.clinic_id != clinic.id:
        raise HTTPException(status_code=404, detail="Token does not belong to this clinic.")
    if token.status not in ("IN_CONSULTATION", "WAITING"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot mark token #{token.token_number} absent from status '{token.status}'.",
        )

    now = utcnow()
    was_active = token.status == "IN_CONSULTATION"
    token.status = "HELD"
    token.held_at = now
    token.started_at = None

    tokens = _ordered_clinic_tokens(db, clinic.id)
    called_token_num = _promote_next_if_open(tokens, clinic, now) if was_active else None

    db.flush()
    alerts = run_smart_alert_check(db, clinic, base_url=base_url)
    db.commit()

    return {
        "action": "HOLD_PATIENT",
        "held_token": token.token_number,
        "called_token": called_token_num,
        "alerts_triggered": len(alerts),
    }


def reinsert_held_patient(
    db: Session,
    clinic: Clinic,
    token: QueueToken,
    *,
    base_url: str,
) -> dict:
    """Re-insert a HELD late-arrival patient at Current_Token + 2.

    Specifically:
    - Keeps the immediate next WAITING patient (`Current_Token + 1`) first in line.
    - Places the re-inserted patient right after that first WAITING patient (`Current_Token + 2`),
      shifting subsequent tokens down by 1 position.
    - If fewer than 1 WAITING patient exists, places the patient at the front of waiting.
    - If recalculated wait time exceeds 25 mins, resets `notified_25m = False` so the
      patient still receives a ~25-minute reminder when their turn approaches again.
    """
    if token.clinic_id != clinic.id:
        raise HTTPException(status_code=404, detail="Token does not belong to this clinic.")
    if token.status != "HELD":
        raise HTTPException(
            status_code=400,
            detail=f"Only HELD tokens can be re-inserted (Token #{token.token_number} is {token.status}).",
        )

    tokens = _ordered_clinic_tokens(db, clinic.id)
    waiting = [t for t in tokens if t.status == "WAITING"]

    if not waiting:
        max_pos = max((t.queue_position for t in tokens), default=0)
        target_pos = max_pos + 1
    else:
        # waiting[0] is Current_Token + 1; placing immediately after waiting[0] is Current_Token + 2.
        target_pos = waiting[0].queue_position + 1
        to_shift = [t for t in tokens if t.id != token.id and t.queue_position >= target_pos]
        for other in sorted(to_shift, key=lambda x: x.queue_position, reverse=True):
            other.queue_position += 1

    token.queue_position = target_pos
    token.status = "WAITING"
    token.held_at = None

    db.flush()
    recalculated_tokens = _ordered_clinic_tokens(db, clinic.id)
    recalculated_metrics = compute_waiting_metrics(recalculated_tokens, clinic.avg_consult_mins)
    _, new_est_wait_mins = recalculated_metrics.get(token.id, (0, 0))
    if new_est_wait_mins > SMART_ALERT_THRESHOLD_MINS:
        token.notified_25m = False
        db.flush()

    alerts = run_smart_alert_check(db, clinic, base_url=base_url)
    db.commit()

    return {
        "action": "REINSERT_PATIENT",
        "reinserted_token": token.token_number,
        "queue_position": token.queue_position,
        "alerts_triggered": len(alerts),
    }


def cancel_patient_token(
    db: Session,
    clinic: Clinic,
    token: QueueToken,
    *,
    base_url: str,
    allow_active: bool = False,
) -> dict:
    """Cancel a patient token and re-evaluate 25-minute smart alerts."""
    if token.clinic_id != clinic.id:
        raise HTTPException(status_code=404, detail="Token does not belong to this clinic.")

    allowed = ("WAITING", "HELD", "IN_CONSULTATION") if allow_active else ("WAITING", "HELD")
    if token.status not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Token #{token.token_number} cannot be cancelled while status is '{token.status}'.",
        )

    now = utcnow()
    was_active = token.status == "IN_CONSULTATION"
    token.status = "CANCELLED"
    token.ended_at = now

    tokens = _ordered_clinic_tokens(db, clinic.id)
    called_token_num = _promote_next_if_open(tokens, clinic, now) if was_active else None

    db.flush()
    alerts = run_smart_alert_check(db, clinic, base_url=base_url)
    db.commit()

    return {
        "action": "CANCEL_TOKEN",
        "cancelled_token": token.token_number,
        "called_token": called_token_num,
        "alerts_triggered": len(alerts),
    }


def update_clinic_status(
    db: Session,
    clinic: Clinic,
    *,
    status: str,
    pause_reason: str | None,
    base_url: str,
) -> dict:
    """Update clinic status (OPEN, PAUSED, CLOSED) and trigger alerts if resumed."""
    prev_status = clinic.status
    clinic.status = status
    clinic.pause_reason = pause_reason if status == "PAUSED" else None

    db.flush()
    alerts: list[NotificationLog] = []
    if prev_status != "OPEN" and status == "OPEN":
        alerts = run_smart_alert_check(db, clinic, base_url=base_url)

    db.commit()
    return {
        "action": "CLINIC_STATUS",
        "status": clinic.status,
        "pause_reason": clinic.pause_reason,
        "alerts_triggered": len(alerts),
    }
