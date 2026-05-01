"""Phone bridge — QR pairing + WebSocket file/clipboard transfer."""
from __future__ import annotations
import asyncio
import base64
import io
import secrets
import socket
import time
from pathlib import Path
from typing import Any

import qrcode
from fastapi import WebSocket

from backend.config import get_settings
from security.audit_log import get_audit


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def generate_qr_data_url(text: str) -> str:
    img = qrcode.make(text)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


class PhoneSession:
    def __init__(self, token: str, expires: float) -> None:
        self.token = token
        self.expires = expires
        self.device_id: str | None = None
        self.name: str = ""
        self.connected_at: float | None = None

    @property
    def expired(self) -> bool:
        return time.time() > self.expires


class PhoneBridge:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._sessions: dict[str, PhoneSession] = {}
        self._connections: dict[str, WebSocket] = {}
        self._dashboard: list[WebSocket] = []

    def new_token(self, ttl: int = 600) -> str:
        token = secrets.token_urlsafe(16)
        self._sessions[token] = PhoneSession(token, time.time() + ttl)
        return token

    def info(self) -> dict[str, Any]:
        ip = get_local_ip()
        port = self.settings.localbuddy_port
        token = self.new_token()
        url = f"http://{ip}:{port}/phone?token={token}"
        return {
            "url": url, "ip": ip, "port": port, "token": token,
            "qr": generate_qr_data_url(url),
        }

    def validate_token(self, token: str) -> bool:
        s = self._sessions.get(token)
        return bool(s and not s.expired)

    async def add_dashboard(self, ws: WebSocket) -> None:
        self._dashboard.append(ws)

    async def remove_dashboard(self, ws: WebSocket) -> None:
        if ws in self._dashboard:
            self._dashboard.remove(ws)

    async def broadcast_dashboard(self, payload: dict[str, Any]) -> None:
        dead = []
        for ws in self._dashboard:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for d in dead:
            self._dashboard.remove(d)

    async def handle(self, ws: WebSocket, token: str) -> None:
        if not self.validate_token(token):
            await ws.close(code=4401, reason="Invalid or expired token")
            return
        device_id = f"phone_{secrets.token_hex(4)}"
        await ws.accept()
        self._connections[device_id] = ws
        await get_audit().log(
            action="phone_connect", details=device_id,
            permission_level=7, approved_by_user=True,
        )
        await self.broadcast_dashboard({"type": "phone_connected", "device_id": device_id})
        # Track in-flight uploads
        uploads: dict[str, dict[str, Any]] = {}
        try:
            while True:
                msg = await ws.receive_json()
                t = msg.get("type")
                if t == "ping":
                    await ws.send_json({"type": "pong", "ts": time.time()})
                elif t == "set_name":
                    s = next((s for s in self._sessions.values() if s.token == token), None)
                    if s:
                        s.name = msg.get("name", "")
                        s.device_id = device_id
                elif t == "clipboard_send":
                    text = msg.get("text", "")
                    try:
                        import pyperclip
                        pyperclip.copy(text)
                        await ws.send_json({"type": "clipboard_ack", "ok": True})
                    except Exception as e:
                        await ws.send_json({"type": "clipboard_ack", "ok": False, "error": str(e)})
                elif t == "file_start":
                    fname = msg.get("name", f"file_{int(time.time())}")
                    fid = msg.get("file_id") or secrets.token_hex(6)
                    out = self.settings.phone_sessions_path / fname
                    out.parent.mkdir(parents=True, exist_ok=True)
                    uploads[fid] = {"path": out, "fp": out.open("wb"), "size": 0}
                    await ws.send_json({"type": "file_ack", "file_id": fid})
                elif t == "file_chunk":
                    fid = msg.get("file_id")
                    data_b64 = msg.get("data", "")
                    if fid in uploads:
                        chunk = base64.b64decode(data_b64)
                        uploads[fid]["fp"].write(chunk)
                        uploads[fid]["size"] += len(chunk)
                elif t == "file_complete":
                    fid = msg.get("file_id")
                    if fid in uploads:
                        uploads[fid]["fp"].close()
                        from memory_engine.sqlite_memory import get_sqlite_memory
                        await get_sqlite_memory().log_transfer(
                            direction="phone_to_pc", device_id=device_id,
                            filename=str(uploads[fid]["path"].name),
                            size=uploads[fid]["size"], status="ok",
                        )
                        await ws.send_json({"type": "file_done", "file_id": fid,
                                           "path": str(uploads[fid]["path"])})
                        await self.broadcast_dashboard({
                            "type": "file_received", "device_id": device_id,
                            "path": str(uploads[fid]["path"]),
                        })
                        del uploads[fid]
                elif t == "chat":
                    text = msg.get("text", "")
                    await self.broadcast_dashboard({
                        "type": "phone_chat", "device_id": device_id, "text": text,
                    })
                    await ws.send_json({"type": "chat_ack"})
        except Exception:
            pass
        finally:
            for u in uploads.values():
                try:
                    u["fp"].close()
                except Exception:
                    pass
            self._connections.pop(device_id, None)
            await self.broadcast_dashboard({"type": "phone_disconnected", "device_id": device_id})
            await get_audit().log(action="phone_disconnect", details=device_id,
                                  permission_level=7, approved_by_user=True)

    def list_devices(self) -> list[dict[str, Any]]:
        return [{"device_id": did, "connected": True} for did in self._connections]


_bridge: PhoneBridge | None = None


def get_phone_bridge() -> PhoneBridge:
    global _bridge
    if _bridge is None:
        _bridge = PhoneBridge()
    return _bridge
