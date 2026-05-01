"""Memory router — facade that combines SQLite, vector, and graph stores."""
from __future__ import annotations
from typing import Any

from .sqlite_memory import get_sqlite_memory
from .vector_memory import get_vector_memory
from .graph_memory import get_graph_memory
from .workflow_memory import get_workflow_memory
from . import entity_extractor


class MemoryRouter:
    def __init__(self) -> None:
        self.sql = get_sqlite_memory()
        self.vec = get_vector_memory()
        self.graph = get_graph_memory()
        self.workflow = get_workflow_memory()

    async def start(self) -> None:
        await self.sql.start()
        self.vec.start()

    async def stop(self) -> None:
        await self.sql.stop()
        self.graph.save()

    async def remember(self, doc_id: str, text: str, metadata: dict[str, Any] | None = None) -> None:
        """Store a semantic memory + extract entities into the graph."""
        self.vec.add(doc_id, text, metadata)
        ents = entity_extractor.extract(text)
        for url in ents["urls"]:
            self.graph.add_node(f"url:{url}", type="Website", label=url)
        for p in ents["paths"]:
            self.graph.add_node(f"path:{p}", type="File", label=p)
        for app in ents["apps"]:
            self.graph.add_node(f"app:{app}", type="App", label=app)

    def search(self, query: str, n: int = 5) -> list[dict[str, Any]]:
        results = []
        if self.vec.available:
            results.extend(self.vec.search(query, n=n))
        results.extend([{"id": r["id"], "document": r.get("label", ""), "metadata": r, "source": "graph"}
                        for r in self.graph.search(query, limit=n)])
        return results


_router: MemoryRouter | None = None


def get_memory() -> MemoryRouter:
    global _router
    if _router is None:
        _router = MemoryRouter()
    return _router
