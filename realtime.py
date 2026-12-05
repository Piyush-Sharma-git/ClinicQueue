"""WebSocket connection manager for real-time clinic and patient tracker broadcasts."""

from __future__ import annotations

import logging
from collections import defaultdict

from fastapi import WebSocket
from sqlalchemy.orm import Session

import queue_service

logger = logging.getLogger("clinicqueue.realtime")


class ConnectionManager:
    """Tracks live WebSocket listeners per clinic slug and per patient token_id."""

    def __init__(self) -> None:
        self.clinic_sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self.token_sockets: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect_clinic(self, clinic_slug: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.clinic_sockets[clinic_slug].add(websocket)

    def disconnect_clinic(self, clinic_slug: str, websocket: WebSocket) -> None:
        self.clinic_sockets[clinic_slug].discard(websocket)
        if not self.clinic_sockets[clinic_slug]:
            self.clinic_sockets.pop(clinic_slug, None)

    async def connect_token(self, token_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.token_sockets[token_id].add(websocket)

    def disconnect_token(self, token_id: str, websocket: WebSocket) -> None:
        self.token_sockets[token_id].discard(websocket)
        if not self.token_sockets[token_id]:
            self.token_sockets.pop(token_id, None)

    async def broadcast_clinic_update(
        self,
        db: Session,
        clinic_slug: str,
        base_url: str,
        last_action: dict | None = None,
    ) -> None:
        """Push updated state to all clinic admin/booking clients and clinic-scoped token trackers."""
        clinic = queue_service.get_clinic_by_slug(db, clinic_slug)
        if not clinic:
            return

        clinic_listeners = list(self.clinic_sockets.get(clinic_slug, set()))
        active_token_ids = {tid for tid, sockets in self.token_sockets.items() if sockets}

        if not clinic_listeners and not active_token_ids:
            return

        all_clinic_tokens = queue_service._ordered_clinic_tokens(db, clinic.id)

        if clinic_listeners:
            state_payload = queue_service.build_clinic_state(
                db,
                clinic,
                base_url=base_url,
                last_action=last_action,
                preloaded_tokens=all_clinic_tokens,
            ).model_dump(mode="json")
            dead_sockets: list[WebSocket] = []
            for ws in clinic_listeners:
                try:
                    await ws.send_json(state_payload)
                except Exception as exc:
                    logger.warning("WebSocket send failed for clinic '%s': %s", clinic_slug, exc)
                    dead_sockets.append(ws)
            for ws in dead_sockets:
                self.disconnect_clinic(clinic_slug, ws)

        if not active_token_ids:
            return

        # Strictly scope subscribed token sockets to tokens belonging to this clinic.
        scoped_tokens = [
            token
            for token in all_clinic_tokens
            if token.clinic_id == clinic.id and token.token_id in active_token_ids
        ]
        if not scoped_tokens:
            return

        shared_metrics = queue_service.compute_waiting_metrics(
            all_clinic_tokens, clinic.avg_consult_mins
        )
        shared_summary = queue_service.build_clinic_summary(clinic, all_clinic_tokens)

        for token in scoped_tokens:
            listeners = list(self.token_sockets.get(token.token_id, set()))
            if not listeners:
                continue
            tracker_payload = queue_service.build_tracker_state(
                db,
                token,
                base_url=base_url,
                preloaded_tokens=all_clinic_tokens,
                preloaded_metrics=shared_metrics,
                preloaded_summary=shared_summary,
            ).model_dump(mode="json")
            dead_token_sockets: list[WebSocket] = []
            for ws in listeners:
                try:
                    await ws.send_json(tracker_payload)
                except Exception as exc:
                    logger.warning(
                        "WebSocket send failed for token '%s': %s", token.token_id, exc
                    )
                    dead_token_sockets.append(ws)
            for ws in dead_token_sockets:
                self.disconnect_token(token.token_id, ws)


manager = ConnectionManager()
