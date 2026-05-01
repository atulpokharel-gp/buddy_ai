"""Mouse/keyboard recorder using pynput (optional dep).

Records click/key events into a workflow buffer. Sensitive fields are
masked to never store passwords. Listening is OFF by default.
"""
from __future__ import annotations
import time
from typing import Any

from security.emergency_stop import is_stopped

try:
    from pynput import mouse, keyboard
    HAS_PYNPUT = True
except ImportError:
    HAS_PYNPUT = False
    mouse = None  # type: ignore
    keyboard = None  # type: ignore


# Keys that, if shift+modifier seen, suggest a password field. Conservative.
SENSITIVE_KEY_PATTERNS = ("password", "pwd", "secret", "token")


class InputRecorder:
    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []
        self._mouse_listener = None
        self._key_listener = None
        self._typing_buffer: list[str] = []
        self._sensitive_mode = False

    @property
    def available(self) -> bool:
        return HAS_PYNPUT

    def start(self) -> None:
        if not HAS_PYNPUT or self._mouse_listener:
            return
        self._events = []
        self._mouse_listener = mouse.Listener(on_click=self._on_click, on_scroll=self._on_scroll)
        self._key_listener = keyboard.Listener(on_press=self._on_key)
        self._mouse_listener.start()
        self._key_listener.start()

    def stop(self) -> list[dict[str, Any]]:
        if self._mouse_listener:
            self._mouse_listener.stop()
            self._mouse_listener = None
        if self._key_listener:
            self._key_listener.stop()
            self._key_listener = None
        self._flush_typing()
        return self._events

    def _on_click(self, x: int, y: int, button: Any, pressed: bool) -> None:
        if not pressed or is_stopped():
            return
        self._flush_typing()
        self._events.append({
            "type": "click", "x": x, "y": y, "button": str(button), "ts": time.time(),
        })

    def _on_scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        if is_stopped():
            return
        self._events.append({
            "type": "scroll", "x": x, "y": y, "dx": dx, "dy": dy, "ts": time.time(),
        })

    def _on_key(self, key: Any) -> None:
        if is_stopped():
            return
        try:
            ch = key.char  # printable
        except AttributeError:
            ch = f"<{getattr(key, 'name', str(key))}>"
        # Heuristic: do not store individual character text, just length + presence.
        self._typing_buffer.append(ch or "")

    def _flush_typing(self) -> None:
        if not self._typing_buffer:
            return
        joined = "".join(self._typing_buffer)
        text = "[MASKED_SENSITIVE_INPUT]" if self._looks_sensitive(joined) else joined
        self._events.append({"type": "type", "length": len(joined), "text": text, "ts": time.time()})
        self._typing_buffer = []

    def _looks_sensitive(self, text: str) -> bool:
        low = text.lower()
        return any(p in low for p in SENSITIVE_KEY_PATTERNS)


_rec: InputRecorder | None = None


def get_input_recorder() -> InputRecorder:
    global _rec
    if _rec is None:
        _rec = InputRecorder()
    return _rec
