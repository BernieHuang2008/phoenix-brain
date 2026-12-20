from __future__ import annotations

import hmac

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from config import access_key
from realtime import manager

router = APIRouter()


@router.websocket("/api/ws")
async def websocket_endpoint(websocket: WebSocket, key: str | None = None) -> None:
    configured = access_key()
    if configured and not hmac.compare_digest(key or "", configured):
        await websocket.close(code=4401)
        return
    await manager.connect(websocket)
    try:
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:  # noqa: BLE001
        manager.disconnect(websocket)
