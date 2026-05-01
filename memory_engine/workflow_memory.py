"""Workflow memory — saves recorded workflows as JSON files + SQLite + graph."""
from __future__ import annotations
import json
import time
import uuid
from pathlib import Path
from typing import Any

from backend.config import get_settings
from memory_engine.sqlite_memory import get_sqlite_memory
from memory_engine.graph_memory import get_graph_memory


class WorkflowMemory:
    def __init__(self) -> None:
        self.settings = get_settings()

    def new_id(self) -> str:
        return f"wf_{uuid.uuid4().hex[:10]}"

    async def save(self, wf: dict[str, Any]) -> str:
        wf.setdefault("id", self.new_id())
        wf.setdefault("created_at", time.time())
        path = self.settings.workflows_path / f"{wf['id']}.json"
        path.write_text(json.dumps(wf, indent=2, ensure_ascii=False), encoding="utf-8")
        await get_sqlite_memory().save_workflow(wf)
        # Add to graph
        g = get_graph_memory()
        g.add_node(wf["id"], type="Workflow", label=wf.get("name", wf["id"]))
        for app in wf.get("apps_used", []):
            app_id = f"app:{app}"
            g.add_node(app_id, type="App", label=app)
            g.add_edge(wf["id"], app_id, relation="STEP_USES_APP")
        for site in wf.get("websites", []):
            site_id = f"site:{site}"
            g.add_node(site_id, type="Website", label=site)
            g.add_edge(wf["id"], site_id, relation="WORKFLOW_USES_WEBSITE")
        for f in wf.get("files_used", []):
            f_id = f"file:{f}"
            g.add_node(f_id, type="File", label=f)
            g.add_edge(f_id, wf["id"], relation="FILE_USED_IN_WORKFLOW")
        return wf["id"]

    async def get(self, wf_id: str) -> dict[str, Any] | None:
        return await get_sqlite_memory().get_workflow(wf_id)

    async def list_all(self) -> list[dict[str, Any]]:
        return await get_sqlite_memory().list_workflows()

    async def delete(self, wf_id: str) -> None:
        path = self.settings.workflows_path / f"{wf_id}.json"
        if path.exists():
            path.unlink()
        await get_sqlite_memory().delete_workflow(wf_id)
        get_graph_memory().remove_node(wf_id)


_wm: WorkflowMemory | None = None


def get_workflow_memory() -> WorkflowMemory:
    global _wm
    if _wm is None:
        _wm = WorkflowMemory()
    return _wm
