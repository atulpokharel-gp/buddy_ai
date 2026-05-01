"""WebSocket connection manager for dashboard real-time updates."""
from __future__ import annotations
from typing import Any
from fastapi import WebSocket


class WSManager:
    def __init__(self) -> None:
        self._clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._clients:
            self._clients.remove(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        dead = []
        for ws in self._clients:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for d in dead:
            self.disconnect(d)


_manager: WSManager | None = None


def get_ws_manager() -> WSManager:
    global _manager
    if _manager is None:
        _manager = WSManager()
    return _manager
