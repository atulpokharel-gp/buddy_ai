"""Capability registry — tracks which features are present.

Used by the missing-feature detector to suggest plugins/upgrades.
"""
from __future__ import annotations
from typing import Any


def detect() -> dict[str, bool]:
    caps: dict[str, bool] = {
        "voice_mode": False, "phone_bridge": True, "android_adb_control": False,
        "browser_agent": False, "terminal_agent": True, "workflow_recorder": False,
        "self_patch": True, "desktop_control": False, "device_discovery_mdns": False,
        "vector_memory": False,
    }
    try:
        import openai  # noqa: F401
        caps["voice_mode"] = True
    except ImportError:
        pass
    try:
        from playwright.async_api import async_playwright  # noqa: F401
        caps["browser_agent"] = True
    except ImportError:
        pass
    try:
        import pynput  # noqa: F401
        caps["workflow_recorder"] = True
    except ImportError:
        pass
    try:
        import pyautogui  # noqa: F401
        caps["desktop_control"] = True
    except ImportError:
        pass
    try:
        import zeroconf  # noqa: F401
        caps["device_discovery_mdns"] = True
    except ImportError:
        pass
    try:
        import chromadb  # noqa: F401
        caps["vector_memory"] = True
    except ImportError:
        pass
    try:
        import shutil
        caps["android_adb_control"] = bool(shutil.which("adb"))
    except Exception:
        pass
    return caps


def detect_missing(requested: str) -> dict[str, Any]:
    caps = detect()
    return {"feature": requested, "available": caps.get(requested, False), "all": caps}
