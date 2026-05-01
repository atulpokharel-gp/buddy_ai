"""Local screen capture + input injection for AnyDesk-style remote control
over the Guide peer tunnel.

Honest scope:
- capture_screen() returns a PNG (base64 if requested) of one monitor.
- do_input(action) clicks/types on the local machine.
- Both are gated by the caller (peer-auth or localhost). This module does NOT
  authorize anything; it just executes.

All heavy imports are lazy so a server without a display can still boot.
"""
from __future__ import annotations

import asyncio
import base64
import io
from concurrent.futures import ThreadPoolExecutor
from typing import Any

_EX = ThreadPoolExecutor(max_workers=2, thread_name_prefix="remotectl")


def _capture_sync(monitor: int = 1, max_width: int = 1280,
                  jpeg: bool = True, quality: int = 70) -> dict[str, Any]:
    import mss  # type: ignore
    from PIL import Image  # type: ignore

    with mss.mss() as sct:
        mons = sct.monitors  # [0]=all, [1..n]=each
        idx = max(1, min(monitor, len(mons) - 1)) if len(mons) > 1 else 0
        mon = mons[idx]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.rgb)

    w, h = img.size
    if w > max_width:
        ratio = max_width / w
        img = img.resize((max_width, int(h * ratio)), Image.BILINEAR)

    buf = io.BytesIO()
    if jpeg:
        img.save(buf, format="JPEG", quality=quality)
        mime = "image/jpeg"
    else:
        img.save(buf, format="PNG", optimize=False)
        mime = "image/png"
    data = buf.getvalue()
    return {
        "width": img.width,
        "height": img.height,
        "src_width": w,
        "src_height": h,
        "mime": mime,
        "size": len(data),
        "b64": base64.b64encode(data).decode("ascii"),
        "monitor": idx,
        "monitors": len(mons) - 1 if len(mons) > 1 else 1,
    }


async def capture_screen(monitor: int = 1, max_width: int = 1280,
                         jpeg: bool = True, quality: int = 70) -> dict[str, Any]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        _EX, _capture_sync, monitor, max_width, jpeg, quality)


def _input_sync(action: dict[str, Any]) -> dict[str, Any]:
    """One input action.
    op: move | click | double_click | right_click | down | up |
        type   (text)
        key    (key, e.g. 'enter', 'escape', 'tab')
        hotkey (keys, e.g. ['ctrl','c'])
        scroll (dy)
    coords: x, y in source-image space; caller passes src_width/src_height too
            so we can re-scale back to the actual screen.
    """
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False  # don't crash if cursor hits 0,0
    pyautogui.PAUSE = 0.02

    op = (action.get("op") or "").lower()
    sx, sy = action.get("src_width"), action.get("src_height")
    x, y = action.get("x"), action.get("y")

    if x is not None and y is not None and sx and sy:
        screen_w, screen_h = pyautogui.size()
        x = int(x * screen_w / sx)
        y = int(y * screen_h / sy)

    if op == "move":
        pyautogui.moveTo(x, y, duration=0.05)
    elif op == "click":
        pyautogui.click(x=x, y=y, button=action.get("button", "left"))
    elif op == "double_click":
        pyautogui.doubleClick(x=x, y=y)
    elif op == "right_click":
        pyautogui.rightClick(x=x, y=y)
    elif op == "down":
        if x is not None: pyautogui.moveTo(x, y)
        pyautogui.mouseDown(button=action.get("button", "left"))
    elif op == "up":
        if x is not None: pyautogui.moveTo(x, y)
        pyautogui.mouseUp(button=action.get("button", "left"))
    elif op == "type":
        pyautogui.typewrite(action.get("text", ""), interval=0.01)
    elif op == "key":
        pyautogui.press(action.get("key", ""))
    elif op == "hotkey":
        keys = action.get("keys") or []
        if keys:
            pyautogui.hotkey(*keys)
    elif op == "scroll":
        pyautogui.scroll(int(action.get("dy", 0)))
    else:
        return {"ok": False, "error": f"unknown_op:{op}"}
    return {"ok": True, "op": op}


async def do_input(action: dict[str, Any]) -> dict[str, Any]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_EX, _input_sync, action)
