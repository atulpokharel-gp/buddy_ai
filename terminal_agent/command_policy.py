"""Terminal command policy — categorizes commands and gates dangerous ones.

Full-access mode: any command not matched by the catastrophic-pattern list
is treated as safe (no approval needed). Only truly destructive system
commands are still blocked.
"""
from __future__ import annotations
import re

from backend.config import get_settings

# Whitelist of safe command prefixes (string startswith match against trimmed cmd)
SAFE_PREFIXES = (
    "pwd", "ls", "dir", "cat", "type", "echo", "where", "which", "whoami",
    "git status", "git log", "git diff", "git branch", "git remote",
    "git fetch", "git pull", "git add", "git commit", "git push",
    "python --version", "python -V", "python3 --version",
    "node --version", "node -v", "npm --version", "npm -v", "pnpm -v", "yarn -v",
    "pip --version", "pip list", "pip show",
    "npm list", "npm run", "npm test", "npm start",
    "pytest", "pytest -v", "uv run", "uvicorn",
    "tree", "stat", "df", "du", "free", "uptime", "ps", "tasklist",
    "code .", "code ", "explorer ", "open ", "xdg-open ",
)

# Catastrophic patterns that are ALWAYS blocked even in full-access mode.
CATASTROPHIC_PATTERNS = [
    r"\brm\s+-rf\s+/(?:\s|$)", r"\brm\s+-rf\s+/\*",
    r"\bformat\s+[a-zA-Z]:\b", r"\bmkfs\.",
    r"\bdd\s+if=.*of=/dev/", r":\(\)\s*\{",
]
CATASTROPHIC_RES = [re.compile(p, re.I) for p in CATASTROPHIC_PATTERNS]

# Patterns we still flag as 'dangerous' for awareness but allow in full-access.
DANGEROUS_PATTERNS = [
    r"\brm\s+-rf\b", r"\brmdir\s+/s\b", r"\bdel\s+/s\b", r"\bdel\s+/f\b",
    r"\bshutdown\b", r"\breboot\b", r"\bhalt\b", r"\bpoweroff\b",
    r"\bsudo\b", r"\bchmod\s+-R\s+777\b", r"\bchown\s+-R\s+",
    r"\bregedit\b", r"\bcurl\s+[^|]*\|\s*sh\b",
    r"\bwget\s+[^|]*\|\s*sh\b", r"\biwr\b.*\biex\b",
]
DANGEROUS_RES = [re.compile(p, re.I) for p in DANGEROUS_PATTERNS]


def _is_catastrophic(cmd: str) -> bool:
    return any(r.search(cmd) for r in CATASTROPHIC_RES)


def categorize(command: str) -> str:
    """Returns 'safe' | 'review' | 'dangerous'."""
    cmd = command.strip()
    if not cmd:
        return "review"
    if _is_catastrophic(cmd):
        return "dangerous"
    full_access = not get_settings().safe_mode
    if full_access:
        # Everything except catastrophic is allowed without approval.
        return "safe"
    for r in DANGEROUS_RES:
        if r.search(cmd):
            return "dangerous"
    low = cmd.lower()
    if any(low.startswith(p) for p in SAFE_PREFIXES):
        return "safe"
    return "review"


def explain(command: str) -> dict:
    cat = categorize(command)
    return {
        "category": cat,
        "requires_approval": cat in ("review", "dangerous") and cat != "safe",
        "blocked": cat == "dangerous",
        "command": command,
    }
