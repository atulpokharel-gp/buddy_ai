"""Voice command router — wake word + stop priority + intent extraction."""
from __future__ import annotations
import re
from typing import Any

from security.emergency_stop import trigger as stop_trigger, clear as stop_clear
from security.audit_log import get_audit
from backend.config import get_settings


# ---------- STOP (absolute priority) ----------
STOP_PATTERNS = [
    r"\b(?:hey\s+)?(?:guide|buddy)[\s,]+stop\b",
    r"\bemergency\s+stop\b",
    r"\bcancel\s+task\b",
    r"\bdisable\s+automation\b",
    r"\bsafe\s+mode\b",
    r"^stop\s*$",
    r"^pause\s*$",
    r"\babort\b",
    r"\bhalt\b",
]
STOP_RES = [re.compile(p, re.I) for p in STOP_PATTERNS]


def detect_stop(text: str) -> bool:
    if not text:
        return False
    return any(r.search(text) for r in STOP_RES)


# ---------- WAKE WORD ----------
def get_wake_phrases() -> list[str]:
    s = get_settings()
    raw = s.voice_wake_phrases or s.voice_wake_phrase or "hey guide,guide"
    return [p.strip().lower() for p in raw.split(",") if p.strip()]


def detect_wake(text: str) -> tuple[bool, str]:
    """Return (matched, remainder_after_wake)."""
    if not text:
        return False, ""
    low = text.lower().strip()
    for phrase in get_wake_phrases():
        m = re.match(rf"^{re.escape(phrase)}\b[,\.\s]*", low)
        if m:
            return True, text[m.end():].strip()
    return False, ""


# ---------- INTENT ROUTING ----------
async def route_command(text: str) -> dict[str, Any]:
    """Route a transcribed command. Returns {action, response, ...}."""
    text = (text or "").strip()
    if not text:
        return {"action": "noop", "response": ""}

    # 1. STOP — always wins
    if detect_stop(text):
        stop_trigger("voice_stop_command")
        await get_audit().log(
            action="emergency_stop",
            details=f"voice: {text!r}",
            permission_level=0,
            approved_by_user=True,
        )
        return {"action": "stop",
                "response": "Stopped. All automation halted. Safe mode active."}

    # 2. WAKE WORD — strip prefix, route the rest
    matched, remainder = detect_wake(text)
    wake_only = False
    if matched:
        if not remainder:
            return {"action": "wake_ack", "wake": True,
                    "response": "I'm listening. What would you like me to do?"}
        text = remainder
        wake_only = True

    low = text.lower()

    # 3. RESUME
    if any(k in low for k in ("resume", "continue", "go on", "carry on", "wake up")):
        stop_clear()
        return {"action": "resume", "response": "Resumed. Ready to help."}

    # 4. RECORDING
    if "start recording" in low or "record this" in low:
        return {"action": "start_recording", "response": "Starting workflow recording."}
    if "stop recording" in low or "end recording" in low:
        return {"action": "stop_recording", "response": "Stopping recording."}

    # 5. MODE switch
    if re.search(r"\b(switch to|use|activate|go)\s+headless\b", low) or low == "headless mode":
        return {"action": "set_mode", "mode": "headless",
                "response": "Switching to headless mode. Terminal-only operations."}
    if re.search(r"\b(switch to|use|activate|go)\s+(head|browser|animated|visual)\b", low) \
            or low in ("head mode", "browser mode", "visual mode"):
        return {"action": "set_mode", "mode": "head",
                "response": "Switching to head mode. Browser and desktop will be visible and animated."}

    # 6. TERMINAL activation
    if re.search(r"\b(open|activate|enter|start)\s+(the\s+)?terminal\b", low):
        return {"action": "activate_terminal",
                "response": "Activating terminal mode. I'm now your shell assistant."}
    if re.search(r"\b(close|exit|leave|quit)\s+(the\s+)?terminal\b", low):
        return {"action": "deactivate_terminal", "response": "Leaving terminal mode."}

    # 7. SCAN
    if "scan" in low and ("computer" in low or "system" in low or "pc" in low or "files" in low):
        return {"action": "scan_pc", "response": "Scanning your computer now. This may take a minute."}
    if "remember my project" in low or "index my files" in low or "learn my files" in low:
        return {"action": "index_files", "response": "Indexing approved folders into memory."}

    # 8. PERMISSION YES/NO
    if low in ("yes", "yeah", "yep", "sure", "ok", "okay", "do it", "go ahead", "approve", "allow", "grant"):
        return {"action": "approve", "response": "Approved."}
    if low in ("no", "nope", "deny", "reject", "don't", "cancel", "block"):
        return {"action": "deny", "response": "Denied."}

    # 9. STATUS
    if any(k in low for k in ("status", "what are you doing", "what's happening", "where are you")):
        return {"action": "status_query", "response": ""}

    # default: send to chat (forwarded if wake matched OR if user typed it)
    return {"action": "chat", "response": "", "text": text, "from_wake": wake_only}
