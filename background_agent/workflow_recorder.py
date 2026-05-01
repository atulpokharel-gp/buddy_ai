"""Workflow recorder — orchestrates input recorder, app tracker, screenshots."""
from __future__ import annotations
import asyncio
import time
import uuid
from typing import Any, Optional

from .input_recorder import get_input_recorder
from .app_tracker import get_app_tracker
from . import screenshot_service
from memory_engine.workflow_memory import get_workflow_memory
from security.audit_log import get_audit
from security.permissions import get_permissions
from security.emergency_stop import is_stopped


class WorkflowRecorder:
    def __init__(self) -> None:
        self._active: bool = False
        self._wf: dict[str, Any] = {}
        self._screenshot_task: Optional[asyncio.Task] = None
        self._screenshot_interval = 4.0

    @property
    def is_recording(self) -> bool:
        return self._active

    async def start(self, name: str = "Untitled workflow", description: str = "") -> dict[str, Any]:
        pm = get_permissions()
        if not pm.has("record_workflow"):
            pm.grant("record_workflow", expires_in_seconds=3600)  # session-style
        self._wf = {
            "id": f"wf_{uuid.uuid4().hex[:10]}",
            "name": name,
            "description": description,
            "created_at": time.time(),
            "apps_used": [],
            "websites": [],
            "files_used": [],
            "steps": [],
            "approval_points": [],
        }
        self._active = True
        get_input_recorder().start()
        self._screenshot_task = asyncio.create_task(self._screenshot_loop())
        await get_audit().log(
            action="recording_start",
            details=f"workflow={self._wf['id']} name={name!r}",
            permission_level=2, approved_by_user=True,
        )
        return {"id": self._wf["id"], "name": name}

    async def stop(self) -> dict[str, Any] | None:
        if not self._active:
            return None
        self._active = False
        if self._screenshot_task:
            self._screenshot_task.cancel()
            try:
                await self._screenshot_task
            except (asyncio.CancelledError, Exception):
                pass
            self._screenshot_task = None
        events = get_input_recorder().stop()
        # Build steps from events + active app at each event
        for e in events:
            step = {**e}
            current = get_app_tracker().current()
            if current:
                step["app"] = current.get("app")
                step["window"] = current.get("title")
                if current.get("app") and current["app"] not in self._wf["apps_used"]:
                    self._wf["apps_used"].append(current["app"])
            self._wf["steps"].append(step)
        wf_id = await get_workflow_memory().save(self._wf)
        await get_audit().log(
            action="recording_stop",
            details=f"workflow={wf_id} steps={len(self._wf['steps'])}",
            permission_level=2, approved_by_user=True,
            extra={"workflow_id": wf_id},
        )
        result = self._wf
        self._wf = {}
        return result

    async def annotate(self, note: str) -> None:
        if not self._active:
            return
        self._wf["steps"].append({"type": "annotation", "text": note, "ts": time.time()})

    async def _screenshot_loop(self) -> None:
        while self._active and not is_stopped():
            try:
                p = screenshot_service.capture()
                if p and self._wf:
                    self._wf["steps"].append({
                        "type": "screenshot", "path": str(p), "ts": time.time(),
                    })
            except Exception:
                pass
            await asyncio.sleep(self._screenshot_interval)


_recorder: WorkflowRecorder | None = None


def get_workflow_recorder() -> WorkflowRecorder:
    global _recorder
    if _recorder is None:
        _recorder = WorkflowRecorder()
    return _recorder
