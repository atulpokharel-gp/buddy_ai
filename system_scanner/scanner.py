"""System scanner — gathers everything LocalBuddy AI knows about the host PC.

Collects: hardware, OS, network, drives, installed apps, running processes,
GPU (best-effort), python env, environment paths. Persists to data/system_info.json
and ingests as graph nodes + a summary into vector memory.
"""
from __future__ import annotations
import asyncio
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from backend.config import get_settings
from memory_engine.graph_memory import get_graph_memory
from memory_engine.memory_router import get_memory


def _safe(fn, default: Any = None) -> Any:
    try:
        return fn()
    except Exception:
        return default


def _hardware() -> dict[str, Any]:
    cpu = {}
    try:
        cpu = {
            "physical_cores": psutil.cpu_count(logical=False),
            "logical_cores": psutil.cpu_count(logical=True),
            "max_freq_mhz": int(psutil.cpu_freq().max) if psutil.cpu_freq() else None,
            "current_percent": psutil.cpu_percent(interval=0.3),
        }
    except Exception:
        pass
    mem = psutil.virtual_memory()
    return {
        "cpu": cpu,
        "memory": {
            "total_gb": round(mem.total / (1024**3), 2),
            "available_gb": round(mem.available / (1024**3), 2),
            "used_percent": mem.percent,
        },
    }


def _os_info() -> dict[str, Any]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": sys.version.split()[0],
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
        "hostname": _safe(socket.gethostname, ""),
        "boot_time": psutil.boot_time(),
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
    }


def _drives() -> list[dict[str, Any]]:
    out = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
            out.append({
                "device": p.device, "mountpoint": p.mountpoint, "fstype": p.fstype,
                "total_gb": round(u.total / (1024**3), 1),
                "free_gb": round(u.free / (1024**3), 1),
                "used_percent": u.percent,
            })
        except Exception:
            continue
    return out


def _network() -> dict[str, Any]:
    ifaces = {}
    try:
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == socket.AF_INET:
                    ifaces[name] = a.address
                    break
    except Exception:
        pass
    return {
        "hostname": _safe(socket.gethostname, ""),
        "interfaces": ifaces,
        "primary_ip": _primary_ip(),
    }


def _primary_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def _gpu() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=4,
            )
            if r.returncode == 0:
                for line in r.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 4:
                        out.append({"name": parts[0], "memory_total_mb": int(parts[1]),
                                    "memory_used_mb": int(parts[2]),
                                    "util_percent": int(parts[3])})
        except Exception:
            pass
    if not out and platform.system() == "Windows":
        try:
            r = subprocess.run(["wmic", "path", "win32_VideoController", "get", "Name"],
                               capture_output=True, text=True, timeout=4)
            for line in r.stdout.splitlines()[1:]:
                ln = line.strip()
                if ln:
                    out.append({"name": ln})
        except Exception:
            pass
    return out


def _installed_apps_windows(limit: int = 200) -> list[str]:
    apps: set[str] = set()
    # Start menu shortcuts
    try:
        roots = [
            Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        for root in roots:
            if root.exists():
                for p in root.rglob("*.lnk"):
                    apps.add(p.stem)
                    if len(apps) >= limit:
                        break
            if len(apps) >= limit:
                break
    except Exception:
        pass
    # winget list (if available, limited)
    if len(apps) < 30 and shutil.which("winget"):
        try:
            r = subprocess.run(["winget", "list", "--accept-source-agreements"],
                               capture_output=True, text=True, timeout=8)
            for line in r.stdout.splitlines()[2:]:
                name = line.split("  ")[0].strip()
                if name and len(name) < 80:
                    apps.add(name)
                if len(apps) >= limit:
                    break
        except Exception:
            pass
    return sorted(apps)[:limit]


def _installed_apps_mac() -> list[str]:
    out = []
    for d in (Path("/Applications"), Path.home() / "Applications"):
        if d.exists():
            for p in d.iterdir():
                if p.suffix == ".app":
                    out.append(p.stem)
    return sorted(set(out))


def _installed_apps_linux() -> list[str]:
    out: set[str] = set()
    for d in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
        if d.exists():
            for p in d.glob("*.desktop"):
                out.add(p.stem)
    return sorted(out)


def _installed_apps() -> list[str]:
    sysname = platform.system()
    if sysname == "Windows":
        return _installed_apps_windows()
    if sysname == "Darwin":
        return _installed_apps_mac()
    return _installed_apps_linux()


def _processes(top_n: int = 12) -> list[dict[str, Any]]:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_percent", "cpu_percent"]):
        try:
            info = p.info
            if info.get("name"):
                procs.append(info)
        except Exception:
            continue
    procs.sort(key=lambda x: (x.get("memory_percent") or 0), reverse=True)
    return procs[:top_n]


def _env_paths() -> dict[str, Any]:
    return {
        "home": str(Path.home()),
        "cwd": os.getcwd(),
        "shell": os.environ.get("SHELL") or os.environ.get("ComSpec") or "",
        "path_count": len(os.environ.get("PATH", "").split(os.pathsep)),
        "tools_present": {
            tool: bool(shutil.which(tool))
            for tool in ("git", "python", "node", "npm", "docker", "code",
                         "ffmpeg", "adb", "ssh", "curl", "ollama")
        },
    }


def scan() -> dict[str, Any]:
    """Synchronous full scan. Returns nested dict."""
    info = {
        "scanned_at": time.time(),
        "os": _os_info(),
        "hardware": _hardware(),
        "drives": _drives(),
        "network": _network(),
        "gpu": _gpu(),
        "installed_apps": _installed_apps(),
        "top_processes": _processes(),
        "environment": _env_paths(),
    }
    # persist
    out = get_settings().data_path / "system_info.json"
    out.write_text(json.dumps(info, indent=2, default=str))
    # ingest into graph
    try:
        _ingest_graph(info)
    except Exception:
        pass
    # ingest summary into vector memory (best-effort, sync-safe)
    try:
        coro = get_memory().remember(
            doc_id=f"system_scan:{int(info['scanned_at'])}",
            text=summarize(info),
            metadata={"type": "system_scan"},
        )
        if asyncio.iscoroutine(coro):
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.ensure_future(coro)
                else:
                    loop.run_until_complete(coro)
            except RuntimeError:
                asyncio.run(coro)
    except Exception:
        pass
    return info


async def scan_async() -> dict[str, Any]:
    return await asyncio.to_thread(scan)


def summarize(info: dict[str, Any]) -> str:
    o = info.get("os", {})
    h = info.get("hardware", {}).get("cpu", {})
    m = info.get("hardware", {}).get("memory", {})
    drives = info.get("drives", [])
    apps = info.get("installed_apps", [])
    gpu = info.get("gpu", [])
    tools = [k for k, v in info.get("environment", {}).get("tools_present", {}).items() if v]
    return (
        f"This computer is {o.get('hostname','')} running {o.get('platform','')} "
        f"as user {o.get('user','')}. CPU has {h.get('logical_cores','?')} logical cores. "
        f"Memory: {m.get('total_gb','?')} GB total, {m.get('used_percent','?')}% used. "
        f"GPU: {', '.join(g.get('name','?') for g in gpu) or 'integrated'}. "
        f"Drives: {len(drives)} mounted. Installed apps detected: {len(apps)} "
        f"(samples: {', '.join(apps[:10])}). "
        f"Developer tools available: {', '.join(tools) or 'none'}. "
        f"Primary IP: {info.get('network',{}).get('primary_ip','')}."
    )


def _ingest_graph(info: dict[str, Any]) -> None:
    g = get_graph_memory()
    user = "user:primary"
    g.add_node(user, type="User", label="User")
    pc_id = f"pc:{info['os'].get('hostname','this-pc')}"
    g.add_node(pc_id, type="Device", label=info["os"].get("hostname", "PC"),
               os=info["os"].get("platform", ""))
    g.add_edge(user, pc_id, relation="owns")
    # apps
    for a in info.get("installed_apps", [])[:50]:
        nid = f"app:{a.lower()}"
        g.add_node(nid, type="App", label=a)
        g.add_edge(pc_id, nid, relation="has_app")
    # tools
    for t, present in info.get("environment", {}).get("tools_present", {}).items():
        if present:
            tid = f"tool:{t}"
            g.add_node(tid, type="Capability", label=t)
            g.add_edge(pc_id, tid, relation="has_tool")
    # drives
    for d in info.get("drives", []):
        nid = f"drive:{d.get('device','').replace(':','').replace('\\\\','')}"
        if nid != "drive:":
            g.add_node(nid, type="File", label=f"Drive {d.get('device','')}",
                       free_gb=d.get("free_gb"))
            g.add_edge(pc_id, nid, relation="has_drive")
