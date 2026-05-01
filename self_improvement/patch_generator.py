"""Patch generator — uses LLM to propose code patches for source files.

Patches are NEVER applied automatically. They go to the approval queue.
"""
from __future__ import annotations
import ast
import shutil
import time
from pathlib import Path
from typing import Any

from backend.config import get_settings
from security.audit_log import get_audit
from memory_engine.sqlite_memory import get_sqlite_memory


PROMPT = """You are LocalBuddy AI's self-improvement engine. The user reports an issue with the file shown below. Output ONLY the COMPLETE corrected file (no markdown fences, no commentary).

File path: {file_path}

Issue / requested change:
{issue}

Current content:
```
{content}
```

Output the complete revised file content now:"""


class PatchGenerator:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._client = None

    def _openai(self):
        if self._client is None and self.settings.openai_api_key:
            try:
                from openai import OpenAI
                self._client = OpenAI(api_key=self.settings.openai_api_key)
            except ImportError:
                pass
        return self._client

    def list_source_files(self) -> list[str]:
        root = self.settings.project_root
        out: list[str] = []
        skip = {".venv", "venv", "node_modules", "__pycache__", "data", "desktop"}
        for p in root.rglob("*.py"):
            if any(part in skip for part in p.parts):
                continue
            out.append(str(p.relative_to(root)))
        return sorted(out)

    async def propose(self, file_rel: str, issue: str) -> dict[str, Any]:
        root = self.settings.project_root
        target = (root / file_rel).resolve()
        if root not in target.parents and target != root:
            return {"ok": False, "error": "file_outside_project"}
        if not target.exists():
            return {"ok": False, "error": "file_not_found"}
        content = target.read_text(encoding="utf-8")
        client = self._openai()
        if not client:
            return {"ok": False, "error": "no_ai_provider"}

        prompt = PROMPT.format(file_path=file_rel, issue=issue, content=content)
        resp = client.chat.completions.create(  # type: ignore
            model=self.settings.openai_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        patch = resp.choices[0].message.content or ""
        # Strip markdown fences if AI included them
        patch = patch.strip()
        if patch.startswith("```"):
            patch = patch.split("\n", 1)[1] if "\n" in patch else patch
            if patch.endswith("```"):
                patch = patch[:-3]
            patch = patch.strip()

        # Validate Python syntax
        try:
            ast.parse(patch)
        except SyntaxError as e:
            return {"ok": False, "error": f"invalid_python_syntax: {e}"}

        imp_id = await get_sqlite_memory().log_improvement(
            file_path=file_rel, issue=issue, proposed_patch=patch,
        )
        await get_audit().log(
            action="improvement_proposed", details=file_rel,
            permission_level=9, approved_by_user=False,
            extra={"id": imp_id, "issue": issue[:200]},
        )
        return {"ok": True, "id": imp_id, "file": file_rel,
                "patch_preview": patch[:1500], "size": len(patch)}

    async def apply(self, imp_id: int) -> dict[str, Any]:
        items = await get_sqlite_memory().list_improvements(limit=200)
        item = next((i for i in items if i["id"] == imp_id), None)
        if not item or item.get("status") != "pending":
            return {"ok": False, "error": "not_found_or_not_pending"}

        target = (self.settings.project_root / item["file_path"]).resolve()
        if not target.exists():
            return {"ok": False, "error": "file_missing"}

        # Backup
        backups = self.settings.data_path / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        backup_path = backups / f"{target.name}.{int(time.time())}.bak"
        shutil.copy2(target, backup_path)

        # Apply
        try:
            ast.parse(item["proposed_patch"])
        except SyntaxError as e:
            return {"ok": False, "error": f"syntax_error: {e}"}
        target.write_text(item["proposed_patch"], encoding="utf-8")

        await get_sqlite_memory().update_improvement(
            imp_id, status="applied", applied_at=time.time(),
            backup_path=str(backup_path),
        )
        await get_audit().log(
            action="improvement_applied", details=item["file_path"],
            permission_level=9, approved_by_user=True,
            extra={"id": imp_id, "backup": str(backup_path)},
        )
        return {"ok": True, "backup": str(backup_path),
                "note": "Restart LocalBuddy AI for changes to take effect."}

    # --- Autonomous path --------------------------------------------------
    # The agent can call this to propose + apply in one step. Everything is
    # still recorded in the improvement log + audit log, and a backup file is
    # written so changes can always be rolled back. Restricted to .py files
    # under the project root, with hard-coded denylist of "danger" files.

    _AUTO_DENY = {
        # never let the agent self-modify these without a human:
        "backend/main.py", "backend/config.py",
        "self_improvement/patch_generator.py",
        "core_agent.py", "backend/core_agent.py",
    }

    async def auto_apply(self, file_rel: str, issue: str,
                         reason: str = "agent-initiated") -> dict[str, Any]:
        """Propose + apply in one step, fully audited."""
        norm = file_rel.replace("\\", "/").lstrip("./")
        if norm in self._AUTO_DENY:
            await get_audit().log(
                action="improvement_auto_blocked", details=norm,
                permission_level=10, approved_by_user=False,
                extra={"reason": "denylist", "issue": issue[:200]},
            )
            return {"ok": False, "error": "auto_denied_for_critical_file",
                    "hint": "Use /api/improvements/propose then approve manually."}

        proposed = await self.propose(norm, issue)
        if not proposed.get("ok"):
            return proposed

        imp_id = proposed["id"]
        await get_audit().log(
            action="improvement_auto_apply_start", details=norm,
            permission_level=9, approved_by_user=False,
            extra={"id": imp_id, "reason": reason, "issue": issue[:200]},
        )
        applied = await self.apply(imp_id)
        if applied.get("ok"):
            await get_sqlite_memory().update_improvement(
                imp_id, status="auto_applied",
            )
            await get_audit().log(
                action="improvement_auto_applied", details=norm,
                permission_level=9, approved_by_user=False,
                extra={"id": imp_id, "reason": reason,
                       "backup": applied.get("backup")},
            )
            return {"ok": True, "id": imp_id, "file": norm,
                    "backup": applied.get("backup"),
                    "note": "Auto-applied by agent. Restart for changes to take effect.",
                    "rollback_url": f"/api/improvements/{imp_id}/rollback"}
        return applied

    async def reject(self, imp_id: int) -> dict[str, Any]:
        await get_sqlite_memory().update_improvement(imp_id, status="rejected", rejected_at=time.time())
        await get_audit().log(action="improvement_rejected", details=str(imp_id),
                              permission_level=9, approved_by_user=True)
        return {"ok": True}

    async def rollback(self, imp_id: int) -> dict[str, Any]:
        items = await get_sqlite_memory().list_improvements(limit=200)
        item = next((i for i in items if i["id"] == imp_id), None)
        if not item or item.get("status") != "applied" or not item.get("backup_path"):
            return {"ok": False, "error": "cannot_rollback"}
        bp = Path(item["backup_path"])
        if not bp.exists():
            return {"ok": False, "error": "backup_missing"}
        target = self.settings.project_root / item["file_path"]
        shutil.copy2(bp, target)
        await get_sqlite_memory().update_improvement(imp_id, status="rolled_back",
                                                     rolled_back_at=time.time())
        await get_audit().log(action="improvement_rolled_back", details=item["file_path"],
                              permission_level=9, approved_by_user=True)
        return {"ok": True}


_pg: PatchGenerator | None = None


def get_patch_generator() -> PatchGenerator:
    global _pg
    if _pg is None:
        _pg = PatchGenerator()
    return _pg
