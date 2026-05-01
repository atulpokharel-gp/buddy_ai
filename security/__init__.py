"""LocalBuddy AI security layer."""
from .audit_log import get_audit
from .emergency_stop import trigger as stop_trigger, clear as stop_clear, is_stopped, check_or_raise, StopRequested
from .permissions import get_permissions
from .approval_gate import get_approval_gate
from . import policy_engine

__all__ = [
    "get_audit", "stop_trigger", "stop_clear", "is_stopped",
    "check_or_raise", "StopRequested", "get_permissions",
    "get_approval_gate", "policy_engine",
]
