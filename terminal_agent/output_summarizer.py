"""Output summarizer — quick heuristic summaries for terminal output."""
from __future__ import annotations
import re


def summarize(stdout: str, stderr: str, exit_code: int) -> dict:
    text = (stderr or "") + "\n" + (stdout or "")
    error_lines = [l for l in text.splitlines() if re.search(r"error|fail|exception|traceback", l, re.I)]
    head = "\n".join(stdout.splitlines()[:8])
    tail = "\n".join(stdout.splitlines()[-8:])
    return {
        "exit_code": exit_code,
        "ok": exit_code == 0,
        "head": head,
        "tail": tail,
        "errors": error_lines[:8],
    }
