"""Shell runner — executes approved commands with timeouts and logging."""
from __future__ import annotations
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .command_policy import categorize
from security.audit_log import get_audit
from security.emergency_stop import is_stopped, StopRequested
from memory_engine.sqlite_memory import get_sqlite_memory


async def run(command: str, cwd: str | None = None, timeout: float = 60.0,
              project: str | None = None, approved: bool = False) -> dict[str, Any]:
    cat = categorize(command)
    if cat == "dangerous":
        await get_audit().log(
            action="terminal_blocked", details=command,
            permission_level=5, approved_by_user=False, result="blocked_dangerous",
        )
        return {"ok": False, "blocked": True, "category": cat,
                "stdout": "", "stderr": "Command is in dangerous list. Manual review required.", "exit_code": -1}
    if cat != "safe" and not approved:
        return {"ok": False, "needs_approval": True, "category": cat,
                "stdout": "", "stderr": "Approval required.", "exit_code": -1}

    if is_stopped():
        raise StopRequested("emergency_stop_active")

    shell_exec = True
    if sys.platform == "win32":
        # Use cmd.exe explicitly
        proc_cmd = command
    else:
        proc_cmd = ["/bin/bash", "-lc", command]
        shell_exec = False

    try:
        proc = await asyncio.create_subprocess_shell(
            command if sys.platform == "win32" else " ".join(proc_cmd) if isinstance(proc_cmd, list) else proc_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd or os.getcwd(),
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            stdout, stderr = await proc.communicate()
            return {"ok": False, "timeout": True, "category": cat,
                    "stdout": stdout.decode("utf-8", "replace"),
                    "stderr": stderr.decode("utf-8", "replace") + "\n[timeout]",
                    "exit_code": -1}
        result = {
            "ok": proc.returncode == 0,
            "category": cat,
            "command": command,
            "exit_code": proc.returncode,
            "stdout": stdout.decode("utf-8", "replace"),
            "stderr": stderr.decode("utf-8", "replace"),
        }
    except Exception as e:
        result = {"ok": False, "error": str(e), "category": cat,
                  "stdout": "", "stderr": str(e), "exit_code": -1, "command": command}

    await get_audit().log(
        action="terminal_run", details=command, permission_level=5,
        approved_by_user=approved or cat == "safe",
        result="ok" if result.get("ok") else f"exit_{result.get('exit_code')}",
    )
    await get_sqlite_memory().log_terminal(
        project=project or "", cwd=cwd or os.getcwd(), command=command,
        exit_code=result.get("exit_code", -1),
        stdout_summary=result.get("stdout", "")[:2000],
        stderr_summary=result.get("stderr", "")[:2000],
        success=1 if result.get("ok") else 0,
    )
    return result
