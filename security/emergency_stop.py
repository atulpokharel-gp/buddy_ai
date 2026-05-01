"""Emergency stop — highest priority signal in the system.

Any module performing automation MUST check `is_stopped()` regularly
and bail out immediately if True. Stop command always wins.
"""
from __future__ import annotations
import threading
import time
from typing import Callable

_stop_event = threading.Event()
_listeners: list[Callable[[str], None]] = []
_last_stop_reason: str = ""
_last_stop_time: float = 0.0


def trigger(reason: str = "user_stop") -> None:
    global _last_stop_reason, _last_stop_time
    _last_stop_reason = reason
    _last_stop_time = time.time()
    _stop_event.set()
    for listener in list(_listeners):
        try:
            listener(reason)
        except Exception:
            pass


def clear() -> None:
    """Resume normal operation. Called explicitly by user from UI."""
    _stop_event.clear()


def is_stopped() -> bool:
    return _stop_event.is_set()


def status() -> dict:
    return {
        "stopped": _stop_event.is_set(),
        "reason": _last_stop_reason,
        "since": _last_stop_time,
    }


def add_listener(callback: Callable[[str], None]) -> None:
    _listeners.append(callback)


def check_or_raise() -> None:
    if _stop_event.is_set():
        raise StopRequested(_last_stop_reason)


class StopRequested(Exception):
    """Raised when the user has issued an emergency stop."""
    pass
