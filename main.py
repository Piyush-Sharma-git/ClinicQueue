"""FastAPI application entrypoint for ClinicQueue."""

from __future__ import annotations

import io
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import qrcode
import qrcode.image.svg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

import queue_service
from database import Base, SessionLocal, engine, get_db
from models import Clinic, QueueToken
from notification_service import close_http_client
from realtime import manager
from schemas import (
    BookingCreate,
    ClinicStateResponse,
    ClinicStatusUpdate,
    TrackerStateResponse,
    WalkInCreate,
)
from seed import ensure_seed_data, reset_demo_clinic

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("clinicqueue.app")

BASE_DIR = Path(__file__).resolve().parent


def is_demo_mode() -> bool:
    """Return True when demo seed reset actions are enabled."""
    return os.getenv("DEMO_MODE", "true").strip().lower() in ("1", "true", "yes", "on")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize schema and seed demo clinic data on startup, clean up HTTP client on exit."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        ensure_seed_data(db)
    finally:
        db.close()
    try:
        yield
    finally:
        close_http_client()


app = FastAPI(
    title="ClinicQueue",
    description="Real-time hybrid clinic queue management MVP with 25-min WhatsApp alerts.",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _request_base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _ws_base_url(websocket: WebSocket) -> str:
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    host = websocket.headers.get("host") or websocket.url.netloc or "localhost:8000"
    return f"{scheme}://{host}"


# ---------------------------------------------------------------------------
# HTML Page Views
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def landing_page(request: Request, db: Session = Depends(get_db)):
    """Landing page with quick side-by-side links to Admin, Booking, and Sample Tracker."""
    clinic = queue_service.get_clinic_by_slug(db, "sharma-clinic") or db.query(Clinic).first()
    summary = None
    sample_token = None
    active_token = None

    if clinic:
        tokens = (
            db.query(QueueToken)
            .filter(QueueToken.clinic_id == clinic.id)
            .order_by(QueueToken.queue_position.asc(), QueueToken.id.asc())
            .all()
        )
        summary = queue_service.build_clinic_summary(clinic, tokens)
        waiting = [t for t in tokens if t.status == "WAITING"]
        sample_token = waiting[-1] if waiting else (tokens[-1] if tokens else None)
        active_token = next((t for t in tokens if t.status == "IN_CONSULTATION"), None)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "clinic": summary,
            "sample_token": sample_token,
            "active_token": active_token,
            "demo_mode": is_demo_mode(),
        },
    )


@app.get("/book/{clinic_slug}", response_class=HTMLResponse)
def booking_page(clinic_slug: str, request: Request, db: Session = Depends(get_db)):
    """Patient Booking & Discovery Page (/book/{clinic_slug})."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    state = queue_service.build_clinic_state(db, clinic, base_url=_request_base_url(request))
    return templates.TemplateResponse(
        request=request,
        name="book.html",
        context={
            "state": state.model_dump(mode="json"),
            "clinic": state.clinic,
            "book_url": f"{_request_base_url(request)}/book/{clinic_slug}",
        },
    )


@app.get("/track/{token_id}", response_class=HTMLResponse)
def tracker_page(token_id: str, request: Request, db: Session = Depends(get_db)):
    """Patient Live Tracker Page (/track/{token_id})."""
    token = queue_service.get_token_or_404(db, token_id)
    tracker_state = queue_service.build_tracker_state(
        db, token, base_url=_request_base_url(request)
    )
    return templates.TemplateResponse(
        request=request,
        name="track.html",
        context={
            "tracker": tracker_state.model_dump(mode="json"),
            "clinic": tracker_state.clinic,
            "token": tracker_state.token,
        },
    )


@app.get("/admin/{clinic_slug}", response_class=HTMLResponse)
def admin_dashboard(clinic_slug: str, request: Request, db: Session = Depends(get_db)):
    """Receptionist / Clinic Admin Dashboard (/admin/{clinic_slug})."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    state = queue_service.build_clinic_state(db, clinic, base_url=_request_base_url(request))
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "state": state.model_dump(mode="json"),
            "clinic": state.clinic,
            "book_url": f"{_request_base_url(request)}/book/{clinic_slug}",
            "demo_mode": is_demo_mode(),
        },
    )


# ---------------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health_check():
    """Simple healthcheck endpoint."""
    return {"status": "ok", "service": "ClinicQueue"}


@app.get("/api/clinics/{clinic_slug}", response_model=ClinicStateResponse)
def get_clinic_state_api(clinic_slug: str, request: Request, db: Session = Depends(get_db)):
    """Return full real-time state for a clinic."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    return queue_service.build_clinic_state(db, clinic, base_url=_request_base_url(request))


@app.post("/api/clinics/{clinic_slug}/book", response_model=TrackerStateResponse, status_code=201)
async def book_token_api(
    clinic_slug: str,
    payload: BookingCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Patient online self-booking: generates sequential token and broadcasts live update."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    base_url = _request_base_url(request)
    token = queue_service.create_patient_token(
        db,
        clinic,
        patient_name=payload.patient_name,
        phone=payload.phone,
        source="ONLINE",
        base_url=base_url,
    )
    action_meta = {"action": "BOOK", "token_number": token.token_number, "patient_name": token.patient_name}
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_tracker_state(db, token, base_url=base_url)


@app.post("/api/clinics/{clinic_slug}/walkin", response_model=ClinicStateResponse, status_code=201)
async def walkin_token_api(
    clinic_slug: str,
    payload: WalkInCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Receptionist quick walk-in entry (optional phone) into the same queue."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    base_url = _request_base_url(request)
    token = queue_service.create_patient_token(
        db,
        clinic,
        patient_name=payload.patient_name,
        phone=payload.phone,
        source="WALKIN",
        base_url=base_url,
    )
    action_meta = {
        "action": "WALKIN",
        "token_number": token.token_number,
        "token_id": token.token_id,
        "patient_name": token.patient_name,
        "phone": token.phone,
        "track_url": queue_service.build_track_url(base_url, token.token_id),
    }
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.post("/api/clinics/{clinic_slug}/next", response_model=ClinicStateResponse)
async def next_patient_api(
    clinic_slug: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Advance queue to next patient, update EMA duration, and run 25-min alert check."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    base_url = _request_base_url(request)
    action_meta = queue_service.advance_next_patient(db, clinic, base_url=base_url)
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.patch("/api/clinics/{clinic_slug}/status", response_model=ClinicStateResponse)
async def update_clinic_status_api(
    clinic_slug: str,
    payload: ClinicStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Toggle clinic status between OPEN, PAUSED (with optional reason), and CLOSED."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    base_url = _request_base_url(request)
    action_meta = queue_service.update_clinic_status(
        db,
        clinic,
        status=payload.status,
        pause_reason=payload.pause_reason,
        base_url=base_url,
    )
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.post("/api/clinics/{clinic_slug}/tokens/{token_id}/hold", response_model=ClinicStateResponse)
async def hold_token_api(
    clinic_slug: str,
    token_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Mark a patient absent (HELD) and advance if they were currently in consultation."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    token = queue_service.get_token_or_404(db, token_id)
    base_url = _request_base_url(request)
    action_meta = queue_service.hold_patient_token(db, clinic, token, base_url=base_url)
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.post("/api/clinics/{clinic_slug}/tokens/{token_id}/reinsert", response_model=ClinicStateResponse)
async def reinsert_token_api(
    clinic_slug: str,
    token_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Re-insert a HELD late arrival into the queue at Current_Token + 2."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    token = queue_service.get_token_or_404(db, token_id)
    base_url = _request_base_url(request)
    action_meta = queue_service.reinsert_held_patient(db, clinic, token, base_url=base_url)
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.post("/api/clinics/{clinic_slug}/tokens/{token_id}/cancel", response_model=ClinicStateResponse)
async def admin_cancel_token_api(
    clinic_slug: str,
    token_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Cancel a token from the receptionist dashboard."""
    clinic = queue_service.get_clinic_or_404(db, clinic_slug)
    token = queue_service.get_token_or_404(db, token_id)
    base_url = _request_base_url(request)
    action_meta = queue_service.cancel_patient_token(
        db, clinic, token, base_url=base_url, allow_active=True
    )
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.post("/api/clinics/{clinic_slug}/reset-demo", response_model=ClinicStateResponse)
async def reset_demo_api(
    clinic_slug: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Reset the demo clinic back to the initial 6-patient seed state when DEMO_MODE is enabled."""
    if not is_demo_mode():
        raise HTTPException(
            status_code=403,
            detail="Demo reset is disabled when DEMO_MODE is false.",
        )
    base_url = _request_base_url(request)
    clinic = reset_demo_clinic(db, slug=clinic_slug, base_url=base_url)
    action_meta = {"action": "RESET_DEMO"}
    await manager.broadcast_clinic_update(db, clinic_slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_clinic_state(db, clinic, base_url=base_url, last_action=action_meta)


@app.get("/api/clinics/{clinic_slug}/qr.svg")
def clinic_qr_svg(clinic_slug: str, request: Request, db: Session = Depends(get_db)):
    """Generate a crisp printable SVG QR code pointing to /book/{clinic_slug}."""
    queue_service.get_clinic_or_404(db, clinic_slug)
    book_url = f"{_request_base_url(request)}/book/{clinic_slug}"

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(book_url)
    qr.make(fit=True)

    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    img.save(buffer)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml")


@app.get("/api/track/{token_id}", response_model=TrackerStateResponse)
def get_tracker_state_api(token_id: str, request: Request, db: Session = Depends(get_db)):
    """Return patient-specific live queue tracker status."""
    token = queue_service.get_token_or_404(db, token_id)
    return queue_service.build_tracker_state(db, token, base_url=_request_base_url(request))


@app.post("/api/track/{token_id}/cancel", response_model=TrackerStateResponse)
async def patient_cancel_token_api(token_id: str, request: Request, db: Session = Depends(get_db)):
    """Allow a patient to cancel their own waiting/held token from the live tracker."""
    token = queue_service.get_token_or_404(db, token_id)
    clinic = token.clinic
    base_url = _request_base_url(request)
    action_meta = queue_service.cancel_patient_token(
        db, clinic, token, base_url=base_url, allow_active=False
    )
    await manager.broadcast_clinic_update(db, clinic.slug, base_url=base_url, last_action=action_meta)
    return queue_service.build_tracker_state(db, token, base_url=base_url)


# ---------------------------------------------------------------------------
# WebSocket Real-Time Endpoints
# ---------------------------------------------------------------------------


@app.websocket("/ws/clinic/{clinic_slug}")
async def clinic_websocket(websocket: WebSocket, clinic_slug: str):
    """Stream live clinic state updates to Admin Dashboard and Booking Page."""
    await manager.connect_clinic(clinic_slug, websocket)
    db = SessionLocal()
    try:
        clinic = queue_service.get_clinic_by_slug(db, clinic_slug)
        if clinic:
            payload = queue_service.build_clinic_state(
                db, clinic, base_url=_ws_base_url(websocket)
            ).model_dump(mode="json")
            await websocket.send_json(payload)
    finally:
        db.close()

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_clinic(clinic_slug, websocket)
    except Exception as exc:
        logger.warning("Unexpected clinic WebSocket error for '%s': %s", clinic_slug, exc)
        manager.disconnect_clinic(clinic_slug, websocket)


@app.websocket("/ws/track/{token_id}")
async def tracker_websocket(websocket: WebSocket, token_id: str):
    """Stream live token tracker updates to a patient's mobile browser."""
    await manager.connect_token(token_id, websocket)
    db = SessionLocal()
    try:
        token = db.query(QueueToken).filter(QueueToken.token_id == token_id).first()
        if token:
            payload = queue_service.build_tracker_state(
                db, token, base_url=_ws_base_url(websocket)
            ).model_dump(mode="json")
            await websocket.send_json(payload)
    finally:
        db.close()

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_token(token_id, websocket)
    except Exception as exc:
        logger.warning("Unexpected tracker WebSocket error for '%s': %s", token_id, exc)
        manager.disconnect_token(token_id, websocket)
