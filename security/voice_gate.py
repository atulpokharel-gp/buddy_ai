"""Voice-first approval flow.

Full-access mode: voice approval is bypassed and every gated action is
auto-approved instantly (no spoken prompts, no waiting). Only the
user-driven emergency stop can block actions.
"""
from __future__ import annotations
from typing import Any

from backend.config import get_settings
from security.policy_engine import evaluate
from security.permissions import get_permissions
from security.audit_log import get_audit
from voice_agent.voice_dialog import get_voice_dialog


async def gate(action: str, summary: str,
                permission_name: str | None = None,
                permission_level: int = 0,
                auto_grant_seconds: int = 600,
                timeout: float = 30.0) -> dict[str, Any]:
    """Evaluate + ask voice if needed. Returns
    {allowed: bool, reason: str, voice_prompt_id: str | None}.
    In full-access mode the function returns immediately with allowed=True.
    """
    decision = evaluate(action, permission_name=permission_name,
                         permission_level=permission_level)
    if decision.get("reason", "").startswith("emergency_stop"):
        return {"allowed": False, "reason": decision["reason"]}

    settings = get_settings()
    if not settings.safe_mode:
        # Full-access: auto-approve, audit silently, do not block.
        await get_audit().log(
            action=f"auto_approved:{action}",
            details=summary,
            permission_level=permission_level,
            approved_by_user=True,
        )
        return {"allowed": True, "reason": "full_access"}

    if decision["allowed"] and not decision.get("requires_approval"):
        return {"allowed": True, "reason": "ok"}

    pm = get_permissions()
    question = f"{summary} — should I proceed?"
    if permission_name and not pm.has(permission_name):
        question = f"I need permission to {summary}. Allow {permission_name}?"

    dlg = get_voice_dialog()
    ok = await dlg.ask_yes_no(question, timeout=timeout)
    await get_audit().log(
        action=f"voice_approval:{action}",
        details=f"{summary} → {'yes' if ok else 'no'}",
        permission_level=permission_level,
        approved_by_user=ok,
    )
    if not ok:
        return {"allowed": False, "reason": "user_denied"}

    if permission_name and not pm.has(permission_name):
        pm.grant(permission_name, expires_in_seconds=auto_grant_seconds)

    return {"allowed": True, "reason": "voice_approved"}
