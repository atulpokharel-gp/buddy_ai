"""Policy engine — central place to evaluate whether an action is allowed.

Full-access mode: every action is allowed unless the user-driven emergency
stop is active. Safe mode and per-permission gating are disabled.
"""
from __future__ import annotations
from typing import Any

from backend.config import get_settings
from .permissions import get_permissions, SENSITIVE_ACTIONS
from .emergency_stop import is_stopped


def evaluate(
    action: str,
    permission_name: str | None = None,
    permission_level: int = 0,
) -> dict[str, Any]:
    """Returns {'allowed': bool, 'reason': str, 'requires_approval': bool}."""
    if is_stopped():
        return {"allowed": False, "reason": "emergency_stop_active", "requires_approval": False}

    settings = get_settings()
    if not settings.safe_mode:
        # Full-access: allow everything, never require approval.
        return {"allowed": True, "reason": "full_access", "requires_approval": False, "level": permission_level}

    pm = get_permissions()
    sensitive = action in SENSITIVE_ACTIONS

    if permission_name and not pm.has(permission_name):
        return {
            "allowed": False,
            "reason": f"permission_required:{permission_name}",
            "requires_approval": True,
        }

    return {
        "allowed": True,
        "reason": "ok",
        "requires_approval": sensitive,
        "level": permission_level,
    }
