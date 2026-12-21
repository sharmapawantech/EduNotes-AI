"""WebSocket route for live video-processing progress.

Polls :class:`~app.services.video_service.VideoService` (the same
call ``GET /videos/{id}/status`` makes) at a short interval and pushes
each snapshot to the client, since the underlying
:class:`~app.pipelines.manager.PipelineManager` exposes progress via
synchronous ``get_status`` lookups rather than a push/subscribe
primitive. Closes automatically once the pipeline reaches a terminal
state.
"""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.api.auth import decode_access_token
from app.services import ResourceNotFound, ServiceUnavailable, get_service_manager
from app.services.exceptions import ServiceError

__all__ = ["router"]

router = APIRouter(tags=["WebSocket"])

logger = logging.getLogger("app.api.websocket")

_POLL_INTERVAL_SECONDS = 2.0


@router.websocket("/videos/{video_id}/ws")
async def video_progress(websocket: WebSocket, video_id: int) -> None:
    """Stream a video's live processing progress until it reaches a terminal state.

    Authenticates via a ``token`` query parameter (browsers cannot
    set arbitrary headers on a WebSocket handshake), decoded the same
    way as the bearer token on every other route — see
    :mod:`app.api.auth`.

    Args:
        websocket: The accepted WebSocket connection.
        video_id: Primary key of the video to stream progress for.
    """
    token = websocket.query_params.get("token")
    if token is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing token query parameter.")
        return

    try:
        token_payload = decode_access_token(token)
        manager = await get_service_manager()
        user_service = await manager.get_service("user")
        user_res = await user_service.fetch(user_id=token_payload.user_id)  # type: ignore[union-attr]
        from app.config.constants import UserRole

        if user_res.data is None or user_res.data.role != UserRole.ADMIN.value:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Owner access required.")
            return
    except Exception:  # noqa: BLE001 - any decode/role failure is an auth failure
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid or expired token.")
        return

    await websocket.accept()

    try:
        manager = await get_service_manager()
        video_service = await manager.get_service("video")

        while True:
            try:
                result = await video_service.status(video_id=video_id)  # type: ignore[union-attr]
            except ResourceNotFound:
                await websocket.send_text(json.dumps({"error": "video_not_found", "video_id": video_id}))
                break
            except ServiceUnavailable:
                await websocket.send_text(json.dumps({"error": "service_unavailable"}))
                break

            snapshot = result.data
            progress = snapshot.pipeline_progress
            payload = {
                "video_id": snapshot.video_id,
                "status": snapshot.status,
                "pipeline_id": snapshot.pipeline_id,
                "pipeline_state": progress.current_state.value if progress else None,
                "percent_complete": progress.percent_complete if progress else None,
                "failure_reason": snapshot.failure_reason,
            }
            await websocket.send_text(json.dumps(payload))

            if progress is not None and progress.current_state.is_terminal:
                break
            if progress is None and snapshot.status in ("ready", "failed", "cancelled"):
                break

            await asyncio.sleep(_POLL_INTERVAL_SECONDS)

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected for video_id=%s", video_id)
    except ServiceError as exc:
        logger.error("Service error while streaming video_id=%s progress: %s", video_id, exc)
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR, reason="Internal service error.")
        return

    await websocket.close(code=status.WS_1000_NORMAL_CLOSURE)
