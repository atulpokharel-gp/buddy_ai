"""Health endpoint helpers."""
from __future__ import annotations
import time
from typing import Any

import psutil

from backend.config import get_settings
from security.emergency_stop import status as stop_status
from self_improvement.capability_registry import detect


_started = time.time()


def get_health() -> dict[str, Any]:
    s = get_settings()
    return {
        "ok": True,
        "uptime": time.time() - _started,
        "stop": stop_status(),
        "safe_mode": s.safe_mode,
        "ai_provider": s.ai_provider,
        "openai_configured": bool(s.openai_api_key),
        "capabilities": detect(),
        "system": {
            "cpu_percent": psutil.cpu_percent(interval=0.0),
            "memory_percent": psutil.virtual_memory().percent,
            "disk_percent": psutil.disk_usage("/").percent if not __import__("sys").platform.startswith("win") else psutil.disk_usage("C:\\").percent,
        },
    }
