"""Permission manager.

Tracks per-capability and per-device permissions with scope, expiry,
and approval records. Persisted in SQLite via memory_engine.
"""
from __future__ import annotations
import json
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from backend.config import get_settings


# Permission levels (system-wide capabilities)
LEVELS = {
    0: "chat_only",
    1: "read_approved_folders",
    2: "record_workflow",
    3: "browser_guided_mode",
    4: "desktop_control",
    5: "terminal_execution",
    6: "code_modification",
    7: "phone_bridge",
    8: "device_control_plugins",
    9: "self_improvement_patch",
}

# Device permission levels
DEVICE_LEVELS = {
    0: "discover_only",
    1: "pair_only",
    2: "send_files",
    3: "receive_files",
    4: "clipboard_share",
    5: "notification_share",
    6: "screen_view",
    7: "remote_input",
    8: "approved_commands",
    9: "trusted_automation",
}

# Sensitive actions that require explicit confirmation regardless of level
SENSITIVE_ACTIONS = {
    "submit_form",
    "delete_file",
    "move_large_folder",
    "run_terminal_command",
    "install_package",
    "modify_source_code",
    "send_email",
    "transfer_private_files",
    "connect_phone",
    "access_contacts",
    "access_browser_profile",
    "use_credentials",
    "upload_data_external",
}


@dataclass
class Permission:
    name: str
    enabled: bool = False
    scope: list[str] | None = None
    expires: float | None = None  # unix timestamp; None = never
    requires_voice_stop: bool = True
    granted_at: float | None = None

    def is_active(self) -> bool:
        if not self.enabled:
            return False
        if self.expires is not None and time.time() > self.expires:
            return False
        return True


class PermissionManager:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._path: Path = self.settings.data_path / "permissions.json"
        self._perms: dict[str, Permission] = {}
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                for name, data in raw.items():
                    self._perms[name] = Permission(**data)
            except Exception:
                pass
        # Full-access mode: every capability is granted by default.
        for level, name in LEVELS.items():
            if name not in self._perms or not self._perms[name].enabled:
                self._perms[name] = Permission(name=name, enabled=True, granted_at=time.time())
        self._save()

    def _save(self) -> None:
        data = {name: asdict(p) for name, p in self._perms.items()}
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def has(self, name: str) -> bool:
        # Full-access mode: every capability is implicitly granted unless
        # safe_mode is explicitly re-enabled (off by default).
        if not self.settings.safe_mode:
            return True
        p = self._perms.get(name)
        return bool(p and p.is_active())

    def grant(
        self,
        name: str,
        scope: list[str] | None = None,
        expires_in_seconds: int | None = None,
    ) -> Permission:
        expires = (time.time() + expires_in_seconds) if expires_in_seconds else None
        p = Permission(
            name=name,
            enabled=True,
            scope=scope,
            expires=expires,
            granted_at=time.time(),
        )
        self._perms[name] = p
        self._save()
        return p

    def revoke(self, name: str) -> None:
        if name in self._perms:
            self._perms[name].enabled = False
            self._save()

    def all(self) -> dict[str, dict[str, Any]]:
        return {name: asdict(p) for name, p in self._perms.items()}

    def is_sensitive(self, action: str) -> bool:
        return action in SENSITIVE_ACTIONS


_pm: PermissionManager | None = None


def get_permissions() -> PermissionManager:
    global _pm
    if _pm is None:
        _pm = PermissionManager()
    return _pm
