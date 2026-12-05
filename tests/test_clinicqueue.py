"""Automated verification suite for ClinicQueue APIs, EMA algorithm, alerts, and WebSockets."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

TEST_DB_PATH = Path(__file__).resolve().parent.parent / "test_clinicqueue.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"

import pytest
from fastapi.testclient import TestClient

from database import Base, SessionLocal, engine
from main import app
from models import Clinic, NotificationLog, QueueToken, utcnow
from seed import reset_demo_clinic


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_db():
    yield
    engine.dispose()
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{TEST_DB_PATH}{suffix}")
        if p.exists():
            p.unlink()


@pytest.fixture(autouse=True)
def fresh_demo_db():
    """Ensure clean schema and deterministic seeded state before every test."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        reset_demo_clinic(db, slug="sharma-clinic", base_url="http://testserver")
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_html_pages_and_qr_endpoint_render(client: TestClient):
    for path in ["/", "/book/sharma-clinic", "/track/sharma-t6", "/admin/sharma-clinic"]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Expected 200 for {path}, got {resp.status_code}"

    qr_resp = client.get("/api/clinics/sharma-clinic/qr.svg")
    assert qr_resp.status_code == 200
    assert "image/svg+xml" in qr_resp.headers["content-type"]
    assert "<svg" in qr_resp.text


def test_seed_state_matches_initial_queue(client: TestClient):
    state = client.get("/api/clinics/sharma-clinic").json()
    assert state["clinic"]["slug"] == "sharma-clinic"
    assert state["clinic"]["doctor_name"] == "Dr. R.K. Sharma"
    assert state["clinic"]["avg_consult_mins"] == pytest.approx(7.0)
    assert state["clinic"]["current_token_number"] == 1
    assert state["clinic"]["total_waiting"] == 5
    assert state["clinic"]["est_wait_mins_new_booking"] == 35

    t6 = client.get("/api/track/sharma-t6").json()
    assert t6["token"]["token_number"] == 6
    assert t6["token"]["patients_ahead"] == 4
    assert t6["token"]["est_wait_mins"] == 28
    assert t6["token"]["notified_25m"] is False
    assert t6["banner_type"] == "waiting"


def test_next_patient_updates_ema_and_triggers_25m_alert_once(client: TestClient):
    resp = client.post("/api/clinics/sharma-clinic/next")
    assert resp.status_code == 200
    data = resp.json()

    # Seed #1 started ~6 mins ago -> 1 <= duration <= 45 -> EMA = 0.7*7.0 + 0.3*~6.0 = ~6.7
    assert data["last_action"]["completed_token"] == 1
    assert data["last_action"]["called_token"] == 2
    assert data["last_action"]["ema_updated"] is True
    assert 6.5 <= data["clinic"]["avg_consult_mins"] <= 6.9
    assert data["clinic"]["current_token_number"] == 2

    # Token #6 should now have 3 patients ahead (~20 mins <= 25) and receive exactly one 25m alert
    t6 = client.get("/api/track/sharma-t6").json()
    assert t6["token"]["patients_ahead"] == 3
    assert t6["token"]["est_wait_mins"] <= 25
    assert t6["token"]["notified_25m"] is True
    assert t6["banner_type"] == "alert_25m"

    db = SessionLocal()
    try:
        alerts_for_6 = (
            db.query(NotificationLog)
            .filter(NotificationLog.token_id == "sharma-t6", NotificationLog.event_type == "ALERT_25M")
            .all()
        )
        assert len(alerts_for_6) == 1
        msg = alerts_for_6[0].message
        assert "Hi Ananya Iyer, Token #6 at Sharma Health Clinic is coming up in ~" in msg
        assert "(Currently serving #2). Please head to the clinic now. Track live:" in msg
    finally:
        db.close()

    # Clicking Next Patient immediately again (< 1 min elapsed) must ignore outlier duration (< 1.0m)
    prev_avg = data["clinic"]["avg_consult_mins"]
    resp2 = client.post("/api/clinics/sharma-clinic/next")
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["last_action"]["ema_updated"] is False
    assert data2["clinic"]["avg_consult_mins"] == pytest.approx(prev_avg)

    # Confirm #6 was NOT spammed a second time
    db = SessionLocal()
    try:
        alerts_for_6_after = (
            db.query(NotificationLog)
            .filter(NotificationLog.token_id == "sharma-t6", NotificationLog.event_type == "ALERT_25M")
            .all()
        )
        assert len(alerts_for_6_after) == 1
    finally:
        db.close()


def test_ema_ignores_upper_outlier_above_45_mins(client: TestClient):
    db = SessionLocal()
    try:
        t1 = db.query(QueueToken).filter(QueueToken.token_id == "sharma-t1").first()
        t1.started_at = utcnow() - timedelta(minutes=60)
        db.commit()
    finally:
        db.close()

    resp = client.post("/api/clinics/sharma-clinic/next").json()
    assert resp["last_action"]["ema_updated"] is False
    assert resp["clinic"]["avg_consult_mins"] == pytest.approx(7.0)


def test_booking_and_walkin_flow_and_validation(client: TestClient):
    # Invalid phone rejected
    bad = client.post(
        "/api/clinics/sharma-clinic/book",
        json={"patient_name": "Meera", "phone": "12345"},
    )
    assert bad.status_code == 422

    # Online booking with +91 formatting normalized
    book_resp = client.post(
        "/api/clinics/sharma-clinic/book",
        json={"patient_name": "Meera Joshi", "phone": "+91 99887-76655"},
    )
    assert book_resp.status_code == 201
    booked = book_resp.json()
    assert booked["token"]["token_number"] == 7
    assert booked["token"]["phone"] == "9988776655"
    assert booked["token"]["source"] == "ONLINE"
    assert booked["token"]["patients_ahead"] == 5

    # Walk-in without phone works in the exact same sequential queue
    walkin_resp = client.post(
        "/api/clinics/sharma-clinic/walkin",
        json={"patient_name": "Suresh Walkin", "phone": None},
    )
    assert walkin_resp.status_code == 201
    walkin_state = walkin_resp.json()
    assert walkin_state["last_action"]["token_number"] == 8
    t8 = next(t for t in walkin_state["tokens"] if t["token_number"] == 8)
    assert t8["source"] == "WALKIN"
    assert t8["phone"] is None
    assert t8["patients_ahead"] == 6


def test_hold_and_reinsert_at_current_plus_2(client: TestClient):
    # Mark active patient #1 absent (HOLD) -> #2 becomes IN_CONSULTATION
    hold_resp = client.post("/api/clinics/sharma-clinic/tokens/sharma-t1/hold")
    assert hold_resp.status_code == 200
    hold_data = hold_resp.json()
    assert hold_data["clinic"]["current_token_number"] == 2
    t1_held = next(t for t in hold_data["tokens"] if t["token_number"] == 1)
    assert t1_held["status"] == "HELD"

    # Re-insert #1 -> placed at Current_Token + 2 (after #3, before #4)
    reinsert_resp = client.post("/api/clinics/sharma-clinic/tokens/sharma-t1/reinsert")
    assert reinsert_resp.status_code == 200
    reinsert_data = reinsert_resp.json()

    waiting_order = [
        t["token_number"] for t in reinsert_data["tokens"] if t["status"] == "WAITING"
    ]
    assert waiting_order == [3, 1, 4, 5, 6]

    t1_after = next(t for t in reinsert_data["tokens"] if t["token_number"] == 1)
    assert t1_after["patients_ahead"] == 1
    assert t1_after["est_wait_mins"] == 7


def test_pause_resume_closed_and_patient_cancel(client: TestClient):
    # Pause clinic
    pause = client.patch(
        "/api/clinics/sharma-clinic/status",
        json={"status": "PAUSED", "pause_reason": "Doctor Break"},
    )
    assert pause.status_code == 200

    # Advancing while paused returns 400
    blocked_next = client.post("/api/clinics/sharma-clinic/next")
    assert blocked_next.status_code == 400

    # Tracker shows pause banner
    t6_paused = client.get("/api/track/sharma-t6").json()
    assert t6_paused["banner_type"] == "paused"
    assert "short break / emergency pause" in t6_paused["banner_title"].lower()
    assert "Doctor Break" in t6_paused["banner_subtitle"]

    # Resume clinic
    resume = client.patch(
        "/api/clinics/sharma-clinic/status",
        json={"status": "OPEN"},
    )
    assert resume.status_code == 200

    # Patient cancels #3 -> #6 moves from 4 ahead (28m) to 3 ahead (21m <= 25) -> 25m alert fires!
    cancel = client.post("/api/track/sharma-t3/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["token"]["status"] == "CANCELLED"
    assert cancel.json()["banner_type"] == "cancelled"

    t6_after_cancel = client.get("/api/track/sharma-t6").json()
    assert t6_after_cancel["token"]["patients_ahead"] == 3
    assert t6_after_cancel["token"]["est_wait_mins"] == 21
    assert t6_after_cancel["token"]["notified_25m"] is True

    # Close clinic -> blocks new bookings
    close = client.patch("/api/clinics/sharma-clinic/status", json={"status": "CLOSED"})
    assert close.status_code == 200
    closed_book = client.post(
        "/api/clinics/sharma-clinic/book",
        json={"patient_name": "Late Patient", "phone": "9876500000"},
    )
    assert closed_book.status_code == 400


def test_websocket_broadcasts_live_updates(client: TestClient):
    with client.websocket_connect("/ws/clinic/sharma-clinic") as admin_ws, client.websocket_connect(
        "/ws/track/sharma-t6"
    ) as track_ws:
        initial_admin = admin_ws.receive_json()
        initial_track = track_ws.receive_json()
        assert initial_admin["clinic"]["current_token_number"] == 1
        assert initial_track["token"]["patients_ahead"] == 4

        # Trigger Next Patient over REST -> both WebSockets receive instant updates
        client.post("/api/clinics/sharma-clinic/next")

        updated_admin = admin_ws.receive_json()
        updated_track = track_ws.receive_json()
        assert updated_admin["clinic"]["current_token_number"] == 2
        assert updated_track["clinic"]["current_token_number"] == 2
        assert updated_track["token"]["patients_ahead"] == 3
        assert updated_track["banner_type"] == "alert_25m"


def test_reinsert_resets_notified_25m_when_wait_exceeds_threshold(client: TestClient):
    db = SessionLocal()
    try:
        clinic = db.query(Clinic).filter(Clinic.slug == "sharma-clinic").first()
        clinic.avg_consult_mins = 28.0
        t2 = db.query(QueueToken).filter(QueueToken.token_id == "sharma-t2").first()
        t2.status = "HELD"
        t2.held_at = utcnow()
        t2.notified_25m = True
        db.commit()
    finally:
        db.close()

    reinsert_resp = client.post("/api/clinics/sharma-clinic/tokens/sharma-t2/reinsert")
    assert reinsert_resp.status_code == 200
    t2_after = next(t for t in reinsert_resp.json()["tokens"] if t["token_number"] == 2)
    assert t2_after["patients_ahead"] == 1
    assert t2_after["est_wait_mins"] == 28
    assert t2_after["notified_25m"] is False


def test_demo_reset_blocked_when_demo_mode_false(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "false")
    blocked = client.post("/api/clinics/sharma-clinic/reset-demo")
    assert blocked.status_code == 403
    assert "DEMO_MODE" in blocked.json()["detail"]

    monkeypatch.setenv("DEMO_MODE", "true")
    allowed = client.post("/api/clinics/sharma-clinic/reset-demo")
    assert allowed.status_code == 200
    assert allowed.json()["last_action"]["action"] == "RESET_DEMO"


def test_websocket_broadcast_scoped_to_clinic(client: TestClient):
    db = SessionLocal()
    try:
        other = Clinic(
            slug="other-clinic",
            name="Other Clinic",
            doctor_name="Dr. Sen",
            status="OPEN",
            avg_consult_mins=7.0,
        )
        db.add(other)
        db.flush()
        other_tok = QueueToken(
            token_id="other-t1",
            clinic_id=other.id,
            token_number=1,
            queue_position=1,
            patient_name="Other Patient",
            phone="9999900000",
            source="ONLINE",
            status="WAITING",
        )
        db.add(other_tok)
        db.commit()
    finally:
        db.close()

    with client.websocket_connect("/ws/track/other-t1") as other_ws:
        initial = other_ws.receive_json()
        assert initial["clinic"]["slug"] == "other-clinic"

        # Advancing sharma-clinic must not broadcast anything to other-t1
        resp = client.post("/api/clinics/sharma-clinic/next")
        assert resp.status_code == 200

        # Confirm other-clinic token state remains untouched
        other_state = client.get("/api/track/other-t1").json()
        assert other_state["token"]["status"] == "WAITING"
        assert other_state["clinic"]["current_token_number"] is None

