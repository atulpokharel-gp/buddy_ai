"""Background agent service — orchestrates trackers and recorders."""
from __future__ import annotations
from .app_tracker import get_app_tracker
from .workflow_recorder import get_workflow_recorder
from .input_recorder import get_input_recorder
from . import screenshot_service


class BackgroundAgent:
    def __init__(self) -> None:
        self.app_tracker = get_app_tracker()
        self.recorder = get_workflow_recorder()
        self.input_recorder = get_input_recorder()

    async def start(self) -> None:
        await self.app_tracker.start()

    async def stop(self) -> None:
        if self.recorder.is_recording:
            await self.recorder.stop()
        await self.app_tracker.stop()


_bg: BackgroundAgent | None = None


def get_background_agent() -> BackgroundAgent:
    global _bg
    if _bg is None:
        _bg = BackgroundAgent()
    return _bg
