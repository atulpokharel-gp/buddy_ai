"""System tray icon for LocalBuddy AI."""
from __future__ import annotations
import threading
import webbrowser
from typing import Callable

try:
    import pystray
    from pystray import MenuItem, Menu
    from PIL import Image, ImageDraw
    HAS_TRAY = True
except ImportError:
    HAS_TRAY = False


def _make_icon(color: tuple[int, int, int] = (124, 92, 255)) -> "Image.Image":
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=color + (255,))
    d.text((22, 16), "L", fill=(255, 255, 255), font=None)
    return img


class TrayApp:
    def __init__(self, port: int = 8000) -> None:
        self.port = port
        self.icon = None
        self.status = "ready"

    def _open(self, _icon=None, _item=None) -> None:
        webbrowser.open(f"http://127.0.0.1:{self.port}")

    def _open_phone(self, _icon=None, _item=None) -> None:
        webbrowser.open(f"http://127.0.0.1:{self.port}/phone")

    def _stop_app(self, _icon=None, _item=None) -> None:
        from security.emergency_stop import trigger
        trigger("tray_stop")

    def _resume(self, _icon=None, _item=None) -> None:
        from security.emergency_stop import clear
        clear()

    def _quit(self, icon=None, _item=None) -> None:
        if icon:
            icon.stop()
        import os
        os._exit(0)

    def run_in_thread(self) -> None:
        if not HAS_TRAY:
            return
        def _run():
            menu = Menu(
                MenuItem("Open Dashboard", self._open, default=True),
                MenuItem("Connect Phone (QR)", self._open_phone),
                Menu.SEPARATOR,
                MenuItem("Emergency STOP", self._stop_app),
                MenuItem("Resume", self._resume),
                Menu.SEPARATOR,
                MenuItem("Quit", self._quit),
            )
            self.icon = pystray.Icon("LocalBuddyAI", _make_icon(), "LocalBuddy AI", menu)
            self.icon.run()
        threading.Thread(target=_run, daemon=True).start()


_tray: TrayApp | None = None


def get_tray(port: int = 8000) -> TrayApp:
    global _tray
    if _tray is None:
        _tray = TrayApp(port)
    return _tray
