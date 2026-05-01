"""Peer-to-peer Guide-to-Guide LAN network.

Each Guide instance can:
  * advertise itself on the LAN via mDNS (_guide._tcp.local.)
  * discover other Guide peers on the LAN
  * pair with a peer using a short numeric code shown on both sides
  * send commands (chat, terminal, scan, file index) to a paired peer
    using a bearer token issued at pair time

This implements peer-to-peer pairing: either side can control the other
once they trust each other. Pairings persist in data/peers.json.
"""
from __future__ import annotations
import asyncio
import json
import secrets
import socket
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from backend.config import get_settings
from security.audit_log import get_audit


SERVICE_TYPE = "_guide._tcp.local."


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class PeerNetwork:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._store: Path = self.settings.data_path / "peers.json"
        self._peers: dict[str, dict[str, Any]] = {}
        self._pending_in: dict[str, dict[str, Any]] = {}   # codes we issued
        self._pending_out: dict[str, dict[str, Any]] = {}  # codes we received
        self._self_id: str = ""
        self._azc = None
        self._service_info = None
        self._http: httpx.AsyncClient | None = None
        self._load()

    # -------------------- persistence --------------------
    def _load(self) -> None:
        if self._store.exists():
            try:
                data = json.loads(self._store.read_text(encoding="utf-8"))
                self._peers = data.get("peers", {})
                self._self_id = data.get("self_id", "")
            except Exception:
                pass
        if not self._self_id:
            self._self_id = f"guide_{uuid.uuid4().hex[:10]}"
            self._save()

    def _save(self) -> None:
        self._store.write_text(json.dumps({
            "self_id": self._self_id,
            "peers": self._peers,
        }, indent=2), encoding="utf-8")

    @property
    def self_id(self) -> str:
        return self._self_id

    # -------------------- mDNS advertise --------------------
    async def advertise(self, port: int, hostname: str | None = None) -> None:
        try:
            from zeroconf.asyncio import AsyncZeroconf
            from zeroconf import ServiceInfo
        except ImportError:
            return
        try:
            self._azc = AsyncZeroconf()
            ip = get_lan_ip()
            host = hostname or socket.gethostname()
            name = f"{host}-{self._self_id[-4:]}.{SERVICE_TYPE}"
            self._service_info = ServiceInfo(
                SERVICE_TYPE,
                name,
                addresses=[socket.inet_aton(ip)],
                port=port,
                properties={
                    b"id": self._self_id.encode(),
                    b"host": host.encode(),
                    b"version": b"1.0",
                },
                server=f"{host}.local.",
            )
            await self._azc.async_register_service(self._service_info)
        except Exception:
            self._azc = None

    async def stop_advertise(self) -> None:
        if self._azc and self._service_info:
            try:
                await self._azc.async_unregister_service(self._service_info)
                await self._azc.async_close()
            except Exception:
                pass
        self._azc = None
        self._service_info = None

    # -------------------- mDNS discover --------------------
    async def discover(self, timeout: float = 3.0) -> list[dict[str, Any]]:
        try:
            from zeroconf.asyncio import AsyncZeroconf, AsyncServiceBrowser, AsyncServiceInfo
            from zeroconf import ServiceListener
        except ImportError:
            return []

        results: list[dict[str, Any]] = []
        queued: set[tuple[str, str]] = set()
        seen_ids: set[str] = set()

        class L(ServiceListener):
            # Queue names; resolve async after browse window so we never call
            # sync get_service_info from the event loop (zeroconf>=0.130).
            def add_service(self, zc, type_, name):
                queued.add((type_, name))
            def update_service(self, zc, type_, name):
                queued.add((type_, name))
            def remove_service(self, zc, type_, name): pass

        try:
            azc = AsyncZeroconf()
            browser = AsyncServiceBrowser(azc.zeroconf, SERVICE_TYPE, listener=L())
            await asyncio.sleep(timeout)
            for type_, name in list(queued):
                try:
                    info = AsyncServiceInfo(type_, name)
                    if not await info.async_request(azc.zeroconf, 1500):
                        continue
                    addrs = [socket.inet_ntoa(a) for a in info.addresses if len(a) == 4]
                    props = {k.decode(): v.decode() for k, v in info.properties.items() if v}
                    pid = props.get("id", name)
                    if pid in seen_ids:
                        continue
                    seen_ids.add(pid)
                    results.append({
                        "id": pid,
                        "host": props.get("host", ""),
                        "address": addrs[0] if addrs else "",
                        "port": info.port,
                        "name": name,
                    })
                except Exception:
                    continue
            await browser.async_cancel()
            await azc.async_close()
        except Exception:
            pass

        # filter out self
        return [r for r in results if r["id"] != self._self_id]

    # -------------------- HTTP client --------------------
    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=20)
        return self._http

    # -------------------- pairing --------------------
    def initiate_pair(self, peer_host: str, peer_port: int, peer_id: str = "") -> dict[str, Any]:
        """Initiator side: generate a short code; the remote will be asked to confirm it."""
        code = f"{secrets.randbelow(1000000):06d}"
        token = secrets.token_urlsafe(24)
        pid = peer_id or f"{peer_host}:{peer_port}"
        self._pending_out[pid] = {
            "peer_id": pid,
            "host": peer_host,
            "port": peer_port,
            "code": code,
            "token": token,
            "expires": time.time() + 300,
        }
        return {"peer_id": pid, "code": code, "token": token,
                "host": peer_host, "port": peer_port,
                "instructions": f"On the remote machine, run pair-accept with code {code}."}

    def receive_pair(self, peer_id: str, peer_host: str, peer_port: int,
                     code: str, token: str) -> dict[str, Any]:
        """Receiver side: store the offered code/token until the user confirms."""
        self._pending_in[peer_id] = {
            "peer_id": peer_id,
            "host": peer_host,
            "port": peer_port,
            "code": code,
            "token": token,
            "expires": time.time() + 300,
        }
        return {"ok": True, "peer_id": peer_id, "code": code,
                "message": "Confirm this code on the receiving machine to trust the peer."}

    def confirm_pair(self, peer_id: str, code: str, role: str = "in") -> dict[str, Any]:
        bucket = self._pending_in if role == "in" else self._pending_out
        p = bucket.get(peer_id)
        if not p or p["code"] != code or time.time() > p["expires"]:
            return {"ok": False, "error": "invalid_or_expired"}
        peer_record = {
            "peer_id": peer_id,
            "host": p["host"],
            "port": p["port"],
            "token": p["token"],
            "paired_at": time.time(),
            "role": role,
        }
        self._peers[peer_id] = peer_record
        self._save()
        bucket.pop(peer_id, None)
        return {"ok": True, "peer": {k: v for k, v in peer_record.items() if k != "token"}}

    def list_peers(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in p.items() if k != "token"}
            for p in self._peers.values()
        ]

    def revoke_peer(self, peer_id: str) -> bool:
        if peer_id in self._peers:
            self._peers.pop(peer_id)
            self._save()
            return True
        return False

    def authenticate(self, peer_id: str, token: str) -> bool:
        p = self._peers.get(peer_id)
        return bool(p and secrets.compare_digest(p.get("token", ""), token))

    # -------------------- command sending --------------------
    async def call_peer(self, peer_id: str, path: str, method: str = "POST",
                        json_body: dict | None = None) -> dict[str, Any]:
        p = self._peers.get(peer_id)
        if not p:
            return {"ok": False, "error": "unknown_peer"}
        url = f"http://{p['host']}:{p['port']}{path}"
        headers = {"X-Guide-Peer-Id": self._self_id, "X-Guide-Peer-Token": p["token"]}
        try:
            c = await self._client()
            r = await c.request(method, url, headers=headers, json=json_body)
            try:
                data = r.json()
            except Exception:
                data = {"raw": r.text}
            return {"ok": r.status_code < 400, "status": r.status_code, "data": data}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def remote_chat(self, peer_id: str, text: str) -> dict[str, Any]:
        return await self.call_peer(peer_id, "/api/peers/exec/chat",
                                     json_body={"text": text})

    async def remote_terminal(self, peer_id: str, command: str) -> dict[str, Any]:
        return await self.call_peer(peer_id, "/api/peers/exec/terminal",
                                     json_body={"command": command})

    async def remote_scan(self, peer_id: str) -> dict[str, Any]:
        return await self.call_peer(peer_id, "/api/peers/exec/scan", json_body={})


_pn: PeerNetwork | None = None


def get_peer_network() -> PeerNetwork:
    global _pn
    if _pn is None:
        _pn = PeerNetwork()
    return _pn


async def offer_pair_to(host: str, port: int) -> dict[str, Any]:
    """Helper used by the API: contact remote `/api/peers/pair/offer` so it
    knows our id, host, port, code, and token."""
    pn = get_peer_network()
    info = pn.initiate_pair(host, port)
    payload = {
        "peer_id": pn.self_id,
        "host": get_lan_ip(),
        "port": pn.settings.localbuddy_port,
        "code": info["code"],
        "token": info["token"],
    }
    try:
        c = await pn._client()
        r = await c.post(f"http://{host}:{port}/api/peers/pair/offer", json=payload, timeout=10)
        info["remote_response"] = r.json()
        info["remote_status"] = r.status_code
    except Exception as e:
        info["remote_error"] = str(e)
    await get_audit().log(action="peer_pair_offer",
                           details=f"to {host}:{port}", permission_level=8,
                           approved_by_user=True)
    return info
