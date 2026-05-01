"""Screenshot service using mss (cross-platform fast capture)."""
from __future__ import annotations
import time
from pathlib import Path
from typing import Optional

from backend.config import get_settings
from security.emergency_stop import is_stopped

try:
    import mss
    import mss.tools
    HAS_MSS = True
except ImportError:
    HAS_MSS = False
    mss = None  # type: ignore


def capture(filename: Optional[str] = None) -> Path | None:
    if not HAS_MSS or is_stopped():
        return None
    settings = get_settings()
    if not filename:
        filename = f"shot_{int(time.time() * 1000)}.png"
    out_path = settings.screenshots_path / filename
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # primary
        img = sct.grab(monitor)
        mss.tools.to_png(img.rgb, img.size, output=str(out_path))
    return out_path
