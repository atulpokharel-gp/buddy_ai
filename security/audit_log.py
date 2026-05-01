"""Audit logging — every sensitive action goes here."""
from __future__ import annotations
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any
import asyncio

from backend.config import get_settings


class AuditLog:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._lock = asyncio.Lock()

    def _path_for_today(self) -> Path:
        today = datetime.now().strftime("%Y-%m-%d")
        return self.settings.audit_log_path / f"audit-{today}.jsonl"

    async def log(
        self,
        action: str,
        details: str = "",
        permission_level: int = 0,
        approved_by_user: bool = False,
        result: str = "ok",
        actor: str = "LocalBuddy AI",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ts_unix": time.time(),
            "actor": actor,
            "action": action,
            "details": details,
            "permission_level": permission_level,
            "approved_by_user": approved_by_user,
            "result": result,
        }
        if extra:
            entry["extra"] = extra
        async with self._lock:
            path = self._path_for_today()
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def log_sync(self, **kwargs: Any) -> dict[str, Any]:
        """Synchronous version for non-async contexts."""
        entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ts_unix": time.time(),
            "actor": kwargs.pop("actor", "LocalBuddy AI"),
            **kwargs,
        }
        path = self._path_for_today()
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    async def tail(self, n: int = 200) -> list[dict[str, Any]]:
        """Read last N audit entries from today's log."""
        path = self._path_for_today()
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()[-n:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


_audit: AuditLog | None = None


def get_audit() -> AuditLog:
    global _audit
    if _audit is None:
        _audit = AuditLog()
    return _audit
