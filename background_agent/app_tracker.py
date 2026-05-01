"""App tracker — periodically records the active window/app."""
from __future__ import annotations
import asyncio
import time
from typing import Optional

import psutil

from memory_engine.sqlite_memory import get_sqlite_memory
from security.emergency_stop import is_stopped


def _get_active_window() -> tuple[str, str, int]:
    """Return (app_name, window_title, pid). Best effort cross-platform."""
    try:
        import sys
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                length = user32.GetWindowTextLengthW(hwnd)
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                pid_int = int(pid.value)
                proc_name = ""
                try:
                    proc_name = psutil.Process(pid_int).name()
                except Exception:
                    pass
                return (proc_name, buff.value, pid_int)
            except Exception:
                return ("", "", 0)
        elif sys.platform == "darwin":
            try:
                from AppKit import NSWorkspace  # type: ignore
                ws = NSWorkspace.sharedWorkspace()
                app = ws.frontmostApplication()
                return (app.localizedName(), app.localizedName(), int(app.processIdentifier()))
            except Exception:
                return ("", "", 0)
        else:
            try:
                import subprocess
                title = subprocess.check_output(
                    ["xdotool", "getactivewindow", "getwindowname"], timeout=1
                ).decode().strip()
                return ("", title, 0)
            except Exception:
                return ("", "", 0)
    except Exception:
        return ("", "", 0)


class AppTracker:
    def __init__(self, interval: float = 5.0) -> None:
        self.interval = interval
        self._task: Optional[asyncio.Task] = None
        self._enabled = False
        self._current: Optional[dict] = None
        self._current_started: float = 0.0

    async def start(self) -> None:
        self._enabled = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._enabled = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        while self._enabled:
            try:
                if is_stopped():
                    await asyncio.sleep(self.interval)
                    continue
                app, title, pid = _get_active_window()
                if not app and not title:
                    await asyncio.sleep(self.interval)
                    continue
                key = f"{app}::{title}"
                now = time.time()
                if not self._current or self._current.get("key") != key:
                    if self._current:
                        await get_sqlite_memory().db.execute(
                            "INSERT INTO app_usage(app_name, window_title, pid, started, ended) VALUES (?,?,?,?,?)",
                            (
                                self._current["app"], self._current["title"],
                                self._current["pid"], self._current_started, now,
                            ),
                        )
                        await get_sqlite_memory().db.commit()
                    self._current = {"key": key, "app": app, "title": title, "pid": pid}
                    self._current_started = now
            except Exception:
                pass
            await asyncio.sleep(self.interval)

    def current(self) -> dict | None:
        if not self._current:
            return None
        return {
            "app": self._current["app"],
            "title": self._current["title"],
            "pid": self._current["pid"],
            "since": self._current_started,
        }


_tracker: AppTracker | None = None


def get_app_tracker() -> AppTracker:
    global _tracker
    if _tracker is None:
        _tracker = AppTracker()
    return _tracker
