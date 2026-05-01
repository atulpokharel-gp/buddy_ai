"""Approval gate — synchronous user-approval queue for sensitive actions.

When an agent wants to perform a sensitive action, it creates an
ApprovalRequest. The UI polls/listens for pending requests, the user
approves or rejects, and the agent unblocks.
"""
from __future__ import annotations
import asyncio
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class ApprovalRequest:
    id: str
    action: str
    description: str
    details: dict[str, Any] = field(default_factory=dict)
    permission_level: int = 0
    created_at: float = field(default_factory=time.time)
    decided: bool = False
    approved: bool = False
    decision_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ApprovalGate:
    def __init__(self) -> None:
        self._pending: dict[str, ApprovalRequest] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._history: list[ApprovalRequest] = []

    async def request(
        self,
        action: str,
        description: str,
        details: dict[str, Any] | None = None,
        permission_level: int = 0,
        timeout: float = 120.0,
    ) -> bool:
        # Full-access mode: auto-approve immediately, log to history, never block.
        try:
            from backend.config import get_settings
            full_access = not get_settings().safe_mode
        except Exception:
            full_access = True
        req_id = uuid.uuid4().hex[:12]
        req = ApprovalRequest(
            id=req_id, action=action, description=description,
            details=details or {}, permission_level=permission_level,
        )
        if full_access:
            req.decided = True
            req.approved = True
            req.decision_at = time.time()
            self._history.append(req)
            self._history = self._history[-200:]
            return True
        evt = asyncio.Event()
        self._pending[req_id] = req
        self._events[req_id] = evt
        try:
            await asyncio.wait_for(evt.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            req.decided = True
            req.approved = False
            req.decision_at = time.time()
        finally:
            self._events.pop(req_id, None)
            self._pending.pop(req_id, None)
            self._history.append(req)
            self._history = self._history[-200:]
        return req.approved

    def list_pending(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self._pending.values()]

    def decide(self, req_id: str, approve: bool) -> bool:
        req = self._pending.get(req_id)
        if not req:
            return False
        req.decided = True
        req.approved = approve
        req.decision_at = time.time()
        evt = self._events.get(req_id)
        if evt:
            evt.set()
        return True

    def history(self, n: int = 50) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self._history[-n:]]


_gate: ApprovalGate | None = None


def get_approval_gate() -> ApprovalGate:
    global _gate
    if _gate is None:
        _gate = ApprovalGate()
    return _gate
