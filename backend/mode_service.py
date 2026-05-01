"""Mode service — head (animated browser/desktop) vs headless (terminal-only).

Persists choice to data/mode.json and graph memory.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any

from backend.config import get_settings
from memory_engine.graph_memory import get_graph_memory


VALID = {"head", "headless"}


def _path() -> Path:
    return get_settings().data_path / "mode.json"


def get_mode() -> dict[str, Any]:
    p = _path()
    if p.exists():
        try:
            return json.loads(p.read_text())
        except Exception:
            pass
    s = get_settings()
    return {"mode": s.operating_mode or "", "terminal_active": s.terminal_active}


def set_mode(mode: str, terminal_active: bool | None = None,
             remote_control_allowed: bool | None = None) -> dict[str, Any]:
    if mode and mode not in VALID:
        raise ValueError(f"mode must be one of {VALID}")
    cur = get_mode()
    if mode:
        cur["mode"] = mode
    if terminal_active is not None:
        cur["terminal_active"] = bool(terminal_active)
    if remote_control_allowed is not None:
        cur["remote_control_allowed"] = bool(remote_control_allowed)
    _path().write_text(json.dumps(cur, indent=2))

    # remember in graph
    try:
        g = get_graph_memory()
        g.add_node("user:primary", type="User", label="User")
        g.add_node(f"mode:{cur['mode']}", type="Concept",
                   label=f"Operating mode: {cur['mode']}")
        g.add_edge("user:primary", f"mode:{cur['mode']}", relation="prefers")
    except Exception:
        pass
    return cur


def is_head() -> bool:
    return get_mode().get("mode") == "head"


def is_headless() -> bool:
    return get_mode().get("mode") == "headless"


def needs_setup() -> bool:
    return not get_mode().get("mode")
