"""File indexer — reads approved folders and ingests file contents into vector memory.

Walks a root, filters by extension/size, embeds each file as a doc in the
ChromaDB collection so the agent can recall project file contents.
"""
from __future__ import annotations
import asyncio
import hashlib
import time
from pathlib import Path
from typing import Any

from backend.config import get_settings
from memory_engine.memory_router import get_memory
from memory_engine.graph_memory import get_graph_memory
from security.audit_log import get_audit


TEXT_EXT = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".scss", ".json",
    ".md", ".txt", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".rs", ".go",
    ".java", ".kt", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".swift", ".rb",
    ".php", ".sh", ".bat", ".ps1", ".sql", ".vue", ".svelte", ".astro",
    ".env.example", ".gitignore", ".dockerfile", "Dockerfile",
}
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__",
             "dist", "build", ".next", ".cache", "target", ".idea",
             ".vscode", "data", "vector_store", ".pytest_cache"}
MAX_FILE_KB = 200
MAX_FILES_PER_RUN = 1500


def _safe_read(p: Path, max_bytes: int = MAX_FILE_KB * 1024) -> str | None:
    try:
        if p.stat().st_size > max_bytes:
            return None
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None


def _doc_id(p: Path) -> str:
    h = hashlib.sha1(str(p.resolve()).encode()).hexdigest()[:16]
    return f"file:{h}"


def _walk(root: Path) -> list[Path]:
    out: list[Path] = []
    try:
        for p in root.rglob("*"):
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            if not p.is_file():
                continue
            if p.suffix.lower() in TEXT_EXT or p.name in TEXT_EXT:
                out.append(p)
                if len(out) >= MAX_FILES_PER_RUN:
                    break
    except Exception:
        pass
    return out


def index_folder(root: str | Path, project: str | None = None) -> dict[str, Any]:
    root_p = Path(root).expanduser().resolve()
    if not root_p.exists() or not root_p.is_dir():
        return {"ok": False, "error": "folder not found", "root": str(root_p)}
    project = project or root_p.name
    files = _walk(root_p)
    indexed = 0
    skipped = 0
    mem = get_memory()
    g = get_graph_memory()
    project_id = f"project:{project.lower()}"
    g.add_node(project_id, type="Project", label=project, root=str(root_p))
    g.add_edge("user:primary", project_id, relation="owns_project")

    for fp in files:
        text = _safe_read(fp)
        if not text:
            skipped += 1
            continue
        rel = str(fp.relative_to(root_p))
        try:
            coro = mem.remember(
                doc_id=_doc_id(fp),
                text=f"# {rel}\n{text[:8000]}",
                metadata={"type": "file", "project": project,
                          "path": str(fp), "ext": fp.suffix},
            )
            if asyncio.iscoroutine(coro):
                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        asyncio.ensure_future(coro)
                    else:
                        loop.run_until_complete(coro)
                except RuntimeError:
                    asyncio.run(coro)
            file_id = _doc_id(fp)
            g.add_node(file_id, type="File", label=rel, path=str(fp))
            g.add_edge(project_id, file_id, relation="contains")
            indexed += 1
        except Exception:
            skipped += 1
            continue
    return {
        "ok": True, "root": str(root_p), "project": project,
        "indexed": indexed, "skipped": skipped, "total_seen": len(files),
        "ts": time.time(),
    }


async def index_folder_async(root: str | Path, project: str | None = None) -> dict[str, Any]:
    res = await asyncio.to_thread(index_folder, root, project)
    await get_audit().log(action="file_index", details=str(res),
                           permission_level=1, approved_by_user=True)
    return res


def list_indexed_projects() -> list[dict[str, Any]]:
    g = get_graph_memory()
    return g.search("", type="Project")
