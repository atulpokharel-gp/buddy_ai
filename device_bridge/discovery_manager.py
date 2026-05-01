"""Universal device bridge — discovery + pairing manager."""
from __future__ import annotations
import asyncio
import socket
import time
import uuid
from typing import Any

from security.audit_log import get_audit
from memory_engine.sqlite_memory import get_sqlite_memory
from memory_engine.graph_memory import get_graph_memory


def _get_local_subnet() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        prefix = ".".join(ip.split(".")[:3])
        return prefix + ".0/24"
    except Exception:
        return "127.0.0.0/24"


class DiscoveryManager:
    """Safe local network discovery via mDNS/zeroconf only."""

    def __init__(self) -> None:
        self._discovered: dict[str, dict[str, Any]] = {}
        self._zc = None

    async def discover_mdns(self, timeout: float = 4.0) -> list[dict[str, Any]]:
        try:
            from zeroconf.asyncio import AsyncZeroconf, AsyncServiceBrowser, AsyncServiceInfo
            from zeroconf import ServiceListener
        except ImportError:
            return []

        results: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        class Listener(ServiceListener):
            # Just queue names — resolve async after browser stops to avoid
            # calling sync get_service_info from the event loop (zeroconf>=0.130).
            def add_service(self, zc, type_, name):
                seen.add((type_, name))
            def update_service(self, zc, type_, name):
                seen.add((type_, name))
            def remove_service(self, zc, type_, name):
                pass

        try:
            azc = AsyncZeroconf()
            services = ["_http._tcp.local.", "_workstation._tcp.local.",
                        "_smb._tcp.local.", "_ipp._tcp.local.", "_ssh._tcp.local."]
            browsers = []
            for svc in services:
                browsers.append(AsyncServiceBrowser(azc.zeroconf, svc, listener=Listener()))
            await asyncio.sleep(timeout)
            # Resolve each discovered service asynchronously.
            for type_, name in list(seen):
                try:
                    info = AsyncServiceInfo(type_, name)
                    if await info.async_request(azc.zeroconf, 1500):
                        results.append({
                            "name": name,
                            "type": type_,
                            "addresses": [socket.inet_ntoa(a) for a in info.addresses if len(a) == 4],
                            "port": info.port,
                            "server": info.server,
                        })
                except Exception:
                    continue
            for b in browsers:
                await b.async_cancel()
            await azc.async_close()
        except Exception:
            pass

        await get_audit().log(action="device_discovery_mdns", details=f"found={len(results)}",
                              permission_level=8, approved_by_user=True)
        return results

    async def discover(self, methods: list[str] | None = None) -> dict[str, Any]:
        methods = methods or ["mdns"]
        out: dict[str, Any] = {"subnet": _get_local_subnet(), "methods": {}}
        if "mdns" in methods:
            out["methods"]["mdns"] = await self.discover_mdns()
        return out


class PairingManager:
    def __init__(self) -> None:
        self._pending: dict[str, dict[str, Any]] = {}

    def start_pairing(self, name: str, type_: str, address: str = "",
                      capabilities: list[str] | None = None) -> dict[str, Any]:
        device_id = f"dev_{uuid.uuid4().hex[:10]}"
        code = f"{int(time.time()) % 1000000:06d}"
        self._pending[device_id] = {
            "device_id": device_id, "name": name, "type": type_,
            "address": address, "code": code, "expires": time.time() + 300,
            "capabilities": capabilities or [],
        }
        return self._pending[device_id]

    async def confirm(self, device_id: str, code: str,
                      permissions: list[str] | None = None) -> dict[str, Any]:
        p = self._pending.get(device_id)
        if not p or p["code"] != code or time.time() > p["expires"]:
            return {"ok": False, "error": "invalid_or_expired"}
        device = {
            "device_id": device_id, "name": p["name"], "type": p["type"],
            "connection": "manual_pair", "trusted": True,
            "permissions": permissions or ["file_transfer"],
            "capabilities": p["capabilities"],
            "address": p["address"], "last_seen": time.time(),
            "created_at": time.time(),
        }
        await get_sqlite_memory().upsert_device(device)
        g = get_graph_memory()
        g.add_node(device_id, type="Device", label=p["name"])
        g.add_edge("user:primary", device_id, relation="USER_OWNS_DEVICE")
        for cap in p["capabilities"]:
            cap_id = f"cap:{cap}"
            g.add_node(cap_id, type="Capability", label=cap)
            g.add_edge(device_id, cap_id, relation="DEVICE_HAS_CAPABILITY")
        del self._pending[device_id]
        await get_audit().log(action="device_paired", details=f"{device_id} ({p['name']})",
                              permission_level=8, approved_by_user=True)
        return {"ok": True, "device": device}


_dm: DiscoveryManager | None = None
_pm: PairingManager | None = None


def get_discovery() -> DiscoveryManager:
    global _dm
    if _dm is None:
        _dm = DiscoveryManager()
    return _dm


def get_pairing() -> PairingManager:
    global _pm
    if _pm is None:
        _pm = PairingManager()
    return _pm
