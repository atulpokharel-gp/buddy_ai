"""Voice dialog manager — voice-driven yes/no permission gate and prompts.

The frontend handles mic capture; this manager keeps a queue of pending voice
prompts that the dashboard polls or receives via WebSocket. Each prompt has:
  id, kind (yes_no | choice | text), question, audio_url (TTS), choices, ttl.

When the user replies via /api/voice/dialog/{id}/answer the future is resolved.
"""
from __future__ import annotations
import asyncio
import time
import uuid
from typing import Any

from backend.websocket_manager import get_ws_manager


class VoiceDialog:
    def __init__(self) -> None:
        self._pending: dict[str, dict[str, Any]] = {}
        self._futures: dict[str, asyncio.Future] = {}

    async def ask(self, kind: str, question: str, choices: list[str] | None = None,
                  ttl: int = 60) -> dict[str, Any]:
        """Ask a question via voice. Returns the prompt dict immediately;
        await `wait(prompt_id)` to get the user's answer."""
        pid = uuid.uuid4().hex[:10]
        prompt = {
            "id": pid, "kind": kind, "question": question,
            "choices": choices or (["yes", "no"] if kind == "yes_no" else []),
            "created_at": time.time(), "ttl": ttl, "answered": False,
        }
        self._pending[pid] = prompt
        loop = asyncio.get_event_loop()
        self._futures[pid] = loop.create_future()
        # broadcast to dashboard so it can speak + open mic
        await get_ws_manager().broadcast({"type": "voice_prompt", "prompt": prompt})
        return prompt

    async def wait(self, pid: str, timeout: float = 60.0) -> str | None:
        fut = self._futures.get(pid)
        if not fut:
            return None
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(pid, None)
            self._futures.pop(pid, None)
            return None

    def answer(self, pid: str, answer: str) -> bool:
        prompt = self._pending.get(pid)
        if not prompt:
            return False
        prompt["answered"] = True
        prompt["answer"] = answer
        fut = self._futures.pop(pid, None)
        if fut and not fut.done():
            fut.set_result(answer)
        return True

    def list_pending(self) -> list[dict[str, Any]]:
        now = time.time()
        out = []
        for p in list(self._pending.values()):
            if not p.get("answered") and (now - p["created_at"]) < p["ttl"]:
                out.append(p)
            elif (now - p["created_at"]) >= p["ttl"]:
                self._pending.pop(p["id"], None)
                self._futures.pop(p["id"], None)
        return out

    async def ask_yes_no(self, question: str, timeout: float = 30.0) -> bool:
        prompt = await self.ask("yes_no", question, ["yes", "no"], ttl=int(timeout))
        ans = await self.wait(prompt["id"], timeout=timeout)
        return (ans or "").lower().strip() in ("yes", "y", "yeah", "yep", "sure",
                                                "ok", "okay", "approve", "allow", "grant")

    async def ask_choice(self, question: str, choices: list[str],
                          timeout: float = 30.0) -> str | None:
        prompt = await self.ask("choice", question, choices, ttl=int(timeout))
        return await self.wait(prompt["id"], timeout=timeout)


_inst: VoiceDialog | None = None


def get_voice_dialog() -> VoiceDialog:
    global _inst
    if _inst is None:
        _inst = VoiceDialog()
    return _inst
