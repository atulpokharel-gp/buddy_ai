"""Desktop control — open apps, click, type, screenshot."""
from __future__ import annotations
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from security.audit_log import get_audit
from security.emergency_stop import check_or_raise
from security.permissions import get_permissions

try:
    import pyautogui
    pyautogui.FAILSAFE = True  # mouse to corner aborts
    HAS_PYAUTO = True
except ImportError:
    HAS_PYAUTO = False
    pyautogui = None  # type: ignore


def _require_perm() -> bool:
    return get_permissions().has("desktop_control")


async def open_app(app: str) -> dict[str, Any]:
    check_or_raise()
    if not _require_perm():
        return {"ok": False, "error": "permission_required:desktop_control"}
    if sys.platform == "win32":
        try:
            subprocess.Popen(["start", "", app], shell=True)
        except Exception as e:
            return {"ok": False, "error": str(e)}
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-a", app])
    else:
        path = shutil.which(app)
        if not path:
            return {"ok": False, "error": "not_found"}
        subprocess.Popen([path])
    await get_audit().log(action="open_app", details=app, permission_level=4, approved_by_user=True)
    return {"ok": True, "app": app}


async def click(x: int, y: int) -> dict[str, Any]:
    check_or_raise()
    if not _require_perm():
        return {"ok": False, "error": "permission_required:desktop_control"}
    if not HAS_PYAUTO:
        return {"ok": False, "error": "pyautogui_not_installed"}
    pyautogui.click(x, y)
    await get_audit().log(action="desktop_click", details=f"({x},{y})", permission_level=4, approved_by_user=True)
    return {"ok": True}


async def type_text(text: str, interval: float = 0.02) -> dict[str, Any]:
    check_or_raise()
    if not _require_perm():
        return {"ok": False, "error": "permission_required:desktop_control"}
    if not HAS_PYAUTO:
        return {"ok": False, "error": "pyautogui_not_installed"}
    pyautogui.typewrite(text, interval=interval)
    await get_audit().log(action="desktop_type", details=f"<{len(text)} chars>",
                          permission_level=4, approved_by_user=True)
    return {"ok": True}


async def hotkey(*keys: str) -> dict[str, Any]:
    check_or_raise()
    if not _require_perm():
        return {"ok": False, "error": "permission_required:desktop_control"}
    if not HAS_PYAUTO:
        return {"ok": False, "error": "pyautogui_not_installed"}
    pyautogui.hotkey(*keys)
    await get_audit().log(action="desktop_hotkey", details="+".join(keys),
                          permission_level=4, approved_by_user=True)
    return {"ok": True}
