"""Windows desktop automation for Guide.

Adapted from the FlaUI-based design in https://github.com/varshney-ansh/airi
but rewritten in pure Python on top of pywinauto + UIAutomation, so it runs
inside the same FastAPI process as the rest of Guide.

Capabilities:
  - launch_app(name)            : start an installed Windows program
  - list_installed_apps(query?) : enumerate Start-Menu / registry entries
  - list_running_windows()      : top-level windows with title + pid
  - ui_inspect(target?, depth?) : dump the UIA element tree of a window
  - ui_action(target, actions)  : click / type / focus / select on elements

Everything is best-effort — Guide is full-access mode, so failures only return
{ok: False, error: ...}. No interactive UAC prompting from here.
"""
from __future__ import annotations
import asyncio
import os
import re
import subprocess
import time
import winreg
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

# pywinauto must be imported lazily — initialising COM at import time
# breaks uvicorn's reload + asyncio loops.
_pwa = None
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="winagent")


def _pwa_app():
    global _pwa
    if _pwa is None:
        from pywinauto import Application, Desktop  # type: ignore
        _pwa = (Application, Desktop)
    return _pwa


# ---------- installed apps index ----------
_APPS_CACHE: list[dict[str, Any]] = []
_APPS_CACHE_AT: float = 0.0


def _scan_registry_apps() -> list[dict[str, Any]]:
    """Read uninstall keys + App Paths to find installed Windows programs."""
    apps: dict[str, dict[str, Any]] = {}
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, sub in roots:
        try:
            with winreg.OpenKey(hive, sub) as k:
                i = 0
                while True:
                    try:
                        name = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        with winreg.OpenKey(k, name) as ck:
                            def _get(v):
                                try: return winreg.QueryValueEx(ck, v)[0]
                                except OSError: return ""
                            display = _get("DisplayName") or name
                            icon = _get("DisplayIcon")
                            install = _get("InstallLocation")
                            publisher = _get("Publisher")
                            exe = ""
                            if icon and icon.lower().endswith(".exe"):
                                exe = icon.split(",", 1)[0].strip('"')
                            if not display.strip():
                                continue
                            apps[display.lower()] = {
                                "name": display,
                                "publisher": publisher,
                                "install_dir": install,
                                "exe": exe,
                                "source": "registry",
                            }
                    except OSError:
                        continue
        except OSError:
            continue
    # App Paths (the registry-blessed launcher list)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as k:
            i = 0
            while True:
                try: name = winreg.EnumKey(k, i)
                except OSError: break
                i += 1
                try:
                    with winreg.OpenKey(k, name) as ck:
                        path = winreg.QueryValueEx(ck, "")[0]
                        nice = name.replace(".exe", "")
                        apps.setdefault(nice.lower(), {
                            "name": nice, "exe": path, "source": "app_paths",
                        })
                except OSError:
                    continue
    except OSError:
        pass
    return list(apps.values())


def _scan_start_menu_shortcuts() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    candidates = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    for root in candidates:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            found.append({
                "name": lnk.stem,
                "exe": str(lnk),  # use .lnk path; Windows resolves it via os.startfile / explorer
                "source": "start_menu",
            })
    return found


def list_installed_apps(query: str | None = None, refresh: bool = False) -> list[dict[str, Any]]:
    global _APPS_CACHE, _APPS_CACHE_AT
    if refresh or not _APPS_CACHE or (time.time() - _APPS_CACHE_AT) > 600:
        merged: dict[str, dict[str, Any]] = {}
        for entry in _scan_registry_apps() + _scan_start_menu_shortcuts():
            key = entry["name"].lower()
            merged.setdefault(key, entry)
        _APPS_CACHE = sorted(merged.values(), key=lambda x: x["name"].lower())
        _APPS_CACHE_AT = time.time()
    if not query:
        return _APPS_CACHE
    q = query.lower()
    return [a for a in _APPS_CACHE if q in a["name"].lower()
            or q in (a.get("publisher") or "").lower()]


# ---------- launch ----------
def _resolve_launcher(name: str) -> tuple[str, list[str]] | None:
    """Find an executable for the requested app name."""
    # 1. exact path
    if os.path.isabs(name) and os.path.exists(name):
        return (name, [])
    # 2. shell-known names
    shell_map = {
        "notepad": ("notepad.exe", []),
        "calculator": ("calc.exe", []),
        "calc": ("calc.exe", []),
        "explorer": ("explorer.exe", []),
        "cmd": ("cmd.exe", []),
        "powershell": ("powershell.exe", []),
        "edge": ("msedge.exe", []),
        "chrome": ("chrome.exe", []),
        "firefox": ("firefox.exe", []),
        "task manager": ("taskmgr.exe", []),
        "settings": ("ms-settings:", []),
    }
    nm = name.strip().lower()
    if nm in shell_map:
        return shell_map[nm]
    # 3. installed-apps lookup
    for app in list_installed_apps():
        if app["name"].lower() == nm or nm in app["name"].lower():
            exe = app.get("exe") or ""
            if exe:
                return (exe, [])
    # 4. shotgun: rely on `start ""` cmd resolver
    return ("cmd", ["/c", "start", "", name])


def launch_app(name: str, *, args: list[str] | None = None,
                wait_for_window: float = 4.0) -> dict[str, Any]:
    """Start an installed Windows program by name. Returns {ok, pid?, window?}."""
    resolved = _resolve_launcher(name)
    if not resolved:
        return {"ok": False, "error": f"could_not_resolve:{name}"}
    exe, base_args = resolved
    full = base_args + (args or [])
    try:
        if exe.endswith(".lnk"):
            os.startfile(exe)
            proc = None
        elif exe.startswith("ms-"):
            os.startfile(exe)
            proc = None
        else:
            proc = subprocess.Popen([exe, *full], shell=False)
    except Exception as e:
        return {"ok": False, "error": f"spawn_failed:{e}"}
    pid = proc.pid if proc else None

    # Try to find a top-level window for it
    window_title = None
    if wait_for_window > 0:
        try:
            from pywinauto import Desktop
            deadline = time.time() + wait_for_window
            while time.time() < deadline:
                try:
                    for w in Desktop(backend="uia").windows():
                        try:
                            if pid and w.process_id() == pid and w.window_text():
                                window_title = w.window_text()
                                break
                        except Exception:
                            continue
                    if window_title:
                        break
                except Exception:
                    pass
                time.sleep(0.25)
        except Exception:
            pass
    return {"ok": True, "pid": pid, "window": window_title, "exe": exe}


# ---------- windows / ui inspect ----------
def list_running_windows() -> list[dict[str, Any]]:
    try:
        from pywinauto import Desktop
        out = []
        for w in Desktop(backend="uia").windows():
            try:
                title = w.window_text()
                if not title:
                    continue
                out.append({
                    "title": title,
                    "pid": w.process_id(),
                    "class_name": w.class_name(),
                    "rect": str(w.rectangle()),
                })
            except Exception:
                continue
        return out
    except Exception as e:
        return [{"error": str(e)}]


def _find_window(target: str | int):
    """Return a pywinauto wrapper for a window matching title (substring) or pid."""
    from pywinauto import Desktop
    desktop = Desktop(backend="uia")
    if isinstance(target, int) or (isinstance(target, str) and target.isdigit()):
        pid = int(target)
        for w in desktop.windows():
            try:
                if w.process_id() == pid:
                    return w
            except Exception:
                continue
        return None
    needle = str(target).lower()
    best = None
    for w in desktop.windows():
        try:
            t = w.window_text() or ""
            if needle in t.lower():
                if best is None or len(t) < len(best.window_text() or ""):
                    best = w
        except Exception:
            continue
    return best


def _serialize_element(el, depth: int, max_depth: int, max_children: int = 30) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try: out["name"] = el.window_text() or ""
    except Exception: out["name"] = ""
    try: out["type"] = el.element_info.control_type or el.class_name()
    except Exception:
        try: out["type"] = el.class_name()
        except Exception: out["type"] = "?"
    try:
        r = el.rectangle()
        out["rect"] = [r.left, r.top, r.right, r.bottom]
    except Exception: pass
    try: out["enabled"] = bool(el.is_enabled())
    except Exception: pass
    try: out["auto_id"] = el.element_info.automation_id
    except Exception: pass
    if depth < max_depth:
        kids = []
        try:
            children = el.children()
        except Exception:
            children = []
        for c in children[:max_children]:
            kids.append(_serialize_element(c, depth + 1, max_depth, max_children))
        if kids:
            out["children"] = kids
    return out


def ui_inspect(target: str | None = None, depth: int = 3) -> dict[str, Any]:
    """Return a serializable UI element tree for the given window."""
    try:
        if target:
            w = _find_window(target)
            if w is None:
                return {"ok": False, "error": "window_not_found"}
            return {"ok": True, "tree": _serialize_element(w, 0, depth)}
        # No target: list visible top-level windows
        return {"ok": True, "windows": list_running_windows()}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------- actions ----------
def _find_descendant(window, selector: dict[str, Any]):
    """Best-effort element finder using name / auto_id / control_type."""
    crit: dict[str, Any] = {}
    if selector.get("auto_id"):    crit["auto_id"] = selector["auto_id"]
    if selector.get("name"):       crit["title"] = selector["name"]
    if selector.get("control_type"): crit["control_type"] = selector["control_type"]
    if not crit:
        return None
    try:
        return window.child_window(**crit)
    except Exception:
        return None


def ui_action(target: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply a list of actions to a window.
    Each action is {op: click|type|focus|set_text|select|close, selector: {...}, value?: str}.
    selector may have name / auto_id / control_type. If selector is omitted the
    action runs on the window itself (useful for `close`, `focus`, `type`).
    """
    try:
        w = _find_window(target)
        if w is None:
            return {"ok": False, "error": "window_not_found"}
        try: w.set_focus()
        except Exception: pass
        results = []
        for act in actions:
            op = (act.get("op") or "").lower()
            sel = act.get("selector") or {}
            val = act.get("value", "")
            el = _find_descendant(w, sel) if sel else w
            r = {"op": op}
            try:
                if op == "click":     el.click_input(); r["ok"] = True
                elif op == "double_click": el.double_click_input(); r["ok"] = True
                elif op == "right_click":  el.right_click_input(); r["ok"] = True
                elif op == "type":
                    from pywinauto.keyboard import send_keys
                    send_keys(val, with_spaces=True); r["ok"] = True
                elif op == "set_text":
                    try: el.set_text(val); r["ok"] = True
                    except Exception:
                        from pywinauto.keyboard import send_keys
                        el.set_focus(); send_keys("^a"); send_keys("{DELETE}"); send_keys(val, with_spaces=True); r["ok"] = True
                elif op == "focus":   el.set_focus(); r["ok"] = True
                elif op == "select":  el.select(val) if val else el.select(); r["ok"] = True
                elif op == "close":   w.close(); r["ok"] = True
                elif op == "minimize": w.minimize(); r["ok"] = True
                elif op == "maximize": w.maximize(); r["ok"] = True
                elif op == "hotkey":
                    from pywinauto.keyboard import send_keys
                    send_keys(val); r["ok"] = True
                else:
                    r["ok"] = False; r["error"] = f"unknown_op:{op}"
            except Exception as e:
                r["ok"] = False; r["error"] = str(e)
            results.append(r)
            time.sleep(0.05)
        return {"ok": all(r.get("ok") for r in results), "results": results}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------- async wrappers (keep COM calls off the main asyncio loop) ----------
async def _run(fn, *args, **kw):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, lambda: fn(*args, **kw))

async def launch_app_async(name: str, **kw): return await _run(launch_app, name, **kw)
async def list_installed_apps_async(query: str | None = None, refresh: bool = False):
    return await _run(list_installed_apps, query, refresh)
async def list_running_windows_async(): return await _run(list_running_windows)
async def ui_inspect_async(target: str | None = None, depth: int = 3):
    return await _run(ui_inspect, target, depth)
async def ui_action_async(target: str, actions: list[dict[str, Any]]):
    return await _run(ui_action, target, actions)
