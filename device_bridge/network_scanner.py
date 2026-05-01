"""LAN + Bluetooth discovery for the dashboard "Network" tab.

Honest scope:
- LAN: ARP cache + ICMP ping sweep + reverse-DNS + lightweight TCP probe of
  common ports (22, 80, 443, 445, 8000, 8080, 8443, 11434).
- Bluetooth: BLE scan via `bleak` if available; otherwise empty list.

We never try to "enter" a device we don't have an agent on. The /connect
endpoint just returns the available paths (guide_peer, http_portal, ssh,
none) so the UI can offer the right action.
"""
from __future__ import annotations
import asyncio
import ipaddress
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

_executor = ThreadPoolExecutor(max_workers=64, thread_name_prefix="netscan")

# ---- OUI vendor lookup (tiny built-in table; covers the common ones) ----
_OUI = {
    "00:50:56": "VMware", "00:0c:29": "VMware", "00:1c:14": "VMware",
    "00:15:5d": "Microsoft Hyper-V", "00:03:ff": "Microsoft",
    "ac:de:48": "Apple-private", "f0:18:98": "Apple", "3c:22:fb": "Apple",
    "a4:83:e7": "Apple", "f4:5c:89": "Apple", "78:4f:43": "Apple",
    "b8:27:eb": "Raspberry Pi", "dc:a6:32": "Raspberry Pi", "e4:5f:01": "Raspberry Pi",
    "00:1a:11": "Google", "f4:f5:d8": "Google", "1c:f2:9a": "Google",
    "00:17:88": "Philips Hue", "ec:b5:fa": "Philips Hue",
    "84:f3:eb": "Espressif", "ec:fa:bc": "Espressif", "24:0a:c4": "Espressif",
    "00:24:e4": "Withings",
    "44:65:0d": "Amazon (Echo/Kindle)", "fc:65:de": "Amazon",
    "b0:ce:18": "Xiaomi", "78:11:dc": "Xiaomi",
    "60:b7:6e": "Samsung", "08:08:c2": "Samsung",
    "00:1d:0f": "TP-Link", "50:c7:bf": "TP-Link", "98:da:c4": "TP-Link",
    "fc:ec:da": "Ubiquiti", "78:8a:20": "Ubiquiti",
    "94:10:3e": "Belkin", "ec:1a:59": "Belkin",
    "00:11:32": "Synology", "00:e0:4c": "Realtek",
    "00:1b:11": "D-Link", "1c:bd:b9": "D-Link",
    "60:38:e0": "Belkin", "60:e3:27": "ZTE",
}


def _vendor(mac: str) -> str:
    if not mac or len(mac) < 8:
        return ""
    return _OUI.get(mac.lower()[:8], "")


# ---- ARP cache (Windows + Linux) ----
def _arp_table() -> list[dict[str, str]]:
    """Read OS ARP cache. Best-effort; returns [{ip,mac}]."""
    out: list[dict[str, str]] = []
    try:
        if sys.platform == "win32":
            res = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=4)
            for line in res.stdout.splitlines():
                m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F-]{17})\s+(\w+)", line)
                if m:
                    ip, mac, kind = m.group(1), m.group(2).replace("-", ":").lower(), m.group(3)
                    if kind.lower() == "dynamic" and not ip.endswith(".255"):
                        out.append({"ip": ip, "mac": mac})
        else:
            res = subprocess.run(["ip", "neigh", "show"], capture_output=True, text=True, timeout=4)
            for line in res.stdout.splitlines():
                m = re.match(r"(\d+\.\d+\.\d+\.\d+)\s+\w+\s+\w+\s+lladdr\s+([0-9a-f:]{17})", line)
                if m:
                    out.append({"ip": m.group(1), "mac": m.group(2).lower()})
    except Exception:
        pass
    return out


def _local_iface() -> tuple[str, str]:
    """Return (local_ip, /24 prefix)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip, ".".join(ip.split(".")[:3]) + ".0/24"
    except Exception:
        return "127.0.0.1", "127.0.0.0/24"


def _ping(ip: str) -> bool:
    """One-shot ping with short timeout. Used to populate the ARP cache."""
    try:
        if sys.platform == "win32":
            res = subprocess.run(["ping", "-n", "1", "-w", "300", ip],
                                 capture_output=True, timeout=2)
        else:
            res = subprocess.run(["ping", "-c", "1", "-W", "1", ip],
                                 capture_output=True, timeout=2)
        return res.returncode == 0
    except Exception:
        return False


def _reverse_dns(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return ""


COMMON_PORTS = {
    22: "ssh",
    80: "http",
    443: "https",
    445: "smb",
    548: "afp",
    631: "ipp",
    1883: "mqtt",
    3389: "rdp",
    5000: "upnp/api",
    5353: "mdns",
    5900: "vnc",
    5901: "vnc-1",
    8000: "guide?",
    8008: "chromecast",
    8080: "http-alt",
    8443: "https-alt",
    8888: "http-alt",
    9100: "raw-print",
    11434: "ollama",
    32400: "plex",
}


def _probe_port(ip: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((ip, port)) == 0
    except Exception:
        return False


def _classify(ports: list[int], hostname: str, vendor: str) -> str:
    h = hostname.lower(); v = vendor.lower()
    if 11434 in ports: return "ollama_host"
    if 32400 in ports: return "media_server"
    if 9100 in ports or "printer" in h or "ipp" in (v or ""): return "printer"
    if 8008 in ports or "chromecast" in h: return "chromecast"
    if 3389 in ports: return "windows_pc"
    if 22 in ports: return "linux_or_pc"
    if 445 in ports: return "smb_share"
    if 80 in ports or 8080 in ports or 443 in ports:
        return "router_or_iot" if any(k in h for k in ["router", "gateway", "tplink", "dlink"]) else "web_device"
    if "raspberry" in v or "pi" in h: return "raspberry_pi"
    if "apple" in v: return "apple_device"
    if "google" in v: return "google_device"
    if "amazon" in v: return "amazon_echo"
    if "philips" in v or "espressif" in v: return "smart_home_iot"
    return "unknown"


async def _scan_one(ip: str, ports_to_probe: list[int]) -> dict[str, Any] | None:
    loop = asyncio.get_event_loop()
    alive = await loop.run_in_executor(_executor, _ping, ip)
    if not alive:
        # Still probe a couple of ports — some hosts block ICMP.
        quick = await loop.run_in_executor(_executor, _probe_port, ip, 80, 0.25)
        if not quick:
            quick = await loop.run_in_executor(_executor, _probe_port, ip, 443, 0.25)
        if not quick:
            return None

    host = await loop.run_in_executor(_executor, _reverse_dns, ip)
    open_ports: list[int] = []
    futs = [loop.run_in_executor(_executor, _probe_port, ip, p, 0.35) for p in ports_to_probe]
    for p, ok in zip(ports_to_probe, await asyncio.gather(*futs)):
        if ok:
            open_ports.append(p)
    return {"ip": ip, "hostname": host, "ports": open_ports}


async def scan_lan(timeout: float = 12.0,
                   ports: list[int] | None = None) -> dict[str, Any]:
    """Full LAN scan: ARP + ping sweep /24 + port probe + classify."""
    started = time.time()
    local_ip, cidr = _local_iface()
    ports_to_probe = ports or list(COMMON_PORTS.keys())

    # 1. ARP cache (fast)
    arp = {a["ip"]: a["mac"] for a in _arp_table()}

    # 2. Ping sweep so unknown hosts populate ARP, then re-read.
    net = ipaddress.ip_network(cidr, strict=False)
    hosts = [str(h) for h in net.hosts()]
    loop = asyncio.get_event_loop()
    # cap concurrency — 64 already, but ensure deadline respected
    deadline = asyncio.get_event_loop().time() + timeout
    sem = asyncio.Semaphore(48)

    async def _scan(ip):
        if asyncio.get_event_loop().time() > deadline:
            return None
        async with sem:
            return await _scan_one(ip, ports_to_probe)

    results = await asyncio.gather(*[_scan(ip) for ip in hosts])
    devices: list[dict[str, Any]] = []
    # Re-read ARP once more to pick up newly-resolved MACs
    arp_post = {a["ip"]: a["mac"] for a in _arp_table()}
    arp = {**arp, **arp_post}

    for r in results:
        if not r:
            continue
        mac = arp.get(r["ip"], "")
        vendor = _vendor(mac)
        ports = r["ports"]
        kind = _classify(ports, r["hostname"], vendor)
        devices.append({
            "ip": r["ip"], "mac": mac, "vendor": vendor,
            "hostname": r["hostname"],
            "open_ports": ports,
            "port_names": [COMMON_PORTS.get(p, str(p)) for p in ports],
            "kind": kind,
            "connect_paths": _paths(r["ip"], ports, kind),
            "is_self": r["ip"] == local_ip,
        })
    devices.sort(key=lambda d: tuple(int(x) for x in d["ip"].split(".")))
    return {
        "subnet": cidr,
        "local_ip": local_ip,
        "scanned": len(hosts),
        "found": len(devices),
        "elapsed": round(time.time() - started, 2),
        "devices": devices,
    }


def _paths(ip: str, ports: list[int], kind: str) -> list[dict[str, Any]]:
    """Available 'connect' actions for this device."""
    out: list[dict[str, Any]] = []
    if 8000 in ports:
        out.append({"path": "guide_peer",
                    "label": "Pair as Guide peer",
                    "url": f"http://{ip}:8000",
                    "agent_can_run_tasks": True})
    if 80 in ports:
        out.append({"path": "http_portal", "label": "Open web portal",
                    "url": f"http://{ip}/", "agent_can_run_tasks": True,
                    "note": "Agent can drive this via browser tools."})
    if 443 in ports:
        out.append({"path": "https_portal", "label": "Open secure portal",
                    "url": f"https://{ip}/", "agent_can_run_tasks": True})
    if 8080 in ports:
        out.append({"path": "http_portal", "label": "Open admin portal :8080",
                    "url": f"http://{ip}:8080/", "agent_can_run_tasks": True})
    if 22 in ports:
        out.append({"path": "ssh", "label": "Connect via SSH",
                    "url": f"ssh://{ip}",
                    "agent_can_run_tasks": True,
                    "note": "Requires credentials. Agent can run shell commands."})
    if 11434 in ports:
        out.append({"path": "ollama", "label": "Use as Ollama backend",
                    "url": f"http://{ip}:11434",
                    "agent_can_run_tasks": True})
    if 3389 in ports:
        out.append({"path": "rdp", "label": "Remote Desktop (RDP)",
                    "url": f"rdp://{ip}",
                    "agent_can_run_tasks": False,
                    "note": "Opens Microsoft Remote Desktop. You log in there."})
    if 5900 in ports or 5901 in ports:
        port = 5900 if 5900 in ports else 5901
        out.append({"path": "vnc", "label": "Screen Sharing (VNC)",
                    "url": f"vnc://{ip}:{port}",
                    "agent_can_run_tasks": False,
                    "note": "Opens system VNC viewer (mac Screen Sharing)."})
    if 9100 in ports:
        out.append({"path": "raw_print", "label": "Send to printer",
                    "url": f"socket://{ip}:9100",
                    "agent_can_run_tasks": False,
                    "note": "Print only — no remote control."})
    if not out:
        out.append({"path": "none", "label": "No agent path available",
                    "url": "", "agent_can_run_tasks": False,
                    "note": "Install Guide on this device, or pair via SSH."})
    return out


# ---- Bluetooth ----
async def scan_bluetooth(timeout: float = 6.0) -> dict[str, Any]:
    """BLE scan via bleak (if installed). Returns list of nearby devices."""
    try:
        from bleak import BleakScanner  # type: ignore
    except ImportError:
        return {"available": False,
                "error": "bleak not installed. pip install bleak",
                "devices": []}
    try:
        found = await BleakScanner.discover(timeout=timeout)
    except Exception as e:
        return {"available": True, "error": str(e), "devices": []}
    devs = []
    for d in found:
        devs.append({
            "address": getattr(d, "address", ""),
            "name": getattr(d, "name", "") or "",
            "rssi": getattr(d, "rssi", None),
            "metadata": dict(getattr(d, "metadata", {}) or {}) if hasattr(d, "metadata") else {},
        })
    devs.sort(key=lambda x: -(x.get("rssi") or -999))
    return {"available": True, "count": len(devs), "devices": devs}
