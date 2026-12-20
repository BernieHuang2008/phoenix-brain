from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self.active: list[WebSocket] = []
        self.loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active:
            self.active.remove(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for websocket in list(self.active):
            try:
                await websocket.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(websocket)
        for websocket in dead:
            self.disconnect(websocket)


manager = ConnectionManager()


def notify(event_type: str, **payload: Any) -> None:
    if not manager.active:
        return
    message = {"type": event_type, **payload}
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = manager.loop
        if loop is None or loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(manager.broadcast(message), loop)
        return
    loop.create_task(manager.broadcast(message))
