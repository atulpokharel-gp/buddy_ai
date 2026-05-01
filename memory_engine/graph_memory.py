"""Knowledge graph memory using NetworkX, persisted as JSON."""
from __future__ import annotations
import json
import time
from pathlib import Path
from typing import Any

import networkx as nx

from backend.config import get_settings


# Allowed node types and edge relations from spec section 12 + 39
NODE_TYPES = {
    "User", "Project", "App", "Window", "Website", "Page", "File", "Folder",
    "Workflow", "Step", "Command", "Error", "Solution", "Plugin", "Device",
    "Permission", "API", "Model", "Memory", "Task", "Connection", "Capability",
    "FileTransfer", "Session", "Sensor",
}


class GraphMemory:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._path: Path = self.settings.data_path / "graph" / "knowledge_graph.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self.g: nx.DiGraph = nx.DiGraph()
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            for n in data.get("nodes", []):
                self.g.add_node(n["id"], **{k: v for k, v in n.items() if k != "id"})
            for e in data.get("edges", []):
                self.g.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
        except Exception:
            pass

    def save(self) -> None:
        data = {
            "nodes": [{"id": n, **self.g.nodes[n]} for n in self.g.nodes],
            "edges": [{"source": s, "target": t, **self.g.edges[s, t]} for s, t in self.g.edges],
        }
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def add_node(self, node_id: str, type: str, label: str = "", **props: Any) -> None:
        attrs = {"type": type, "label": label or node_id, "ts": time.time(), **props}
        self.g.add_node(node_id, **attrs)
        self.save()

    def add_edge(self, source: str, target: str, relation: str, **props: Any) -> None:
        self.g.add_edge(source, target, relation=relation, ts=time.time(), **props)
        self.save()

    def remove_node(self, node_id: str) -> None:
        if node_id in self.g:
            self.g.remove_node(node_id)
            self.save()

    def neighbors(self, node_id: str) -> list[dict[str, Any]]:
        if node_id not in self.g:
            return []
        out = []
        for n in self.g.neighbors(node_id):
            out.append({
                "id": n,
                **self.g.nodes[n],
                "edge": self.g.edges[node_id, n],
            })
        return out

    def search(self, query: str, type: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        q = query.lower()
        out = []
        for n, attrs in self.g.nodes(data=True):
            if type and attrs.get("type") != type:
                continue
            label = str(attrs.get("label", n)).lower()
            if q in n.lower() or q in label:
                out.append({"id": n, **attrs})
                if len(out) >= limit:
                    break
        return out

    def to_dict(self, max_nodes: int = 500) -> dict[str, Any]:
        nodes_iter = list(self.g.nodes(data=True))[:max_nodes]
        node_ids = {n for n, _ in nodes_iter}
        return {
            "nodes": [{"id": n, **a} for n, a in nodes_iter],
            "edges": [
                {"source": s, "target": t, **self.g.edges[s, t]}
                for s, t in self.g.edges if s in node_ids and t in node_ids
            ],
        }

    def stats(self) -> dict[str, Any]:
        types: dict[str, int] = {}
        for _, a in self.g.nodes(data=True):
            t = a.get("type", "?")
            types[t] = types.get(t, 0) + 1
        return {
            "nodes": self.g.number_of_nodes(),
            "edges": self.g.number_of_edges(),
            "types": types,
        }


_gm: GraphMemory | None = None


def get_graph_memory() -> GraphMemory:
    global _gm
    if _gm is None:
        _gm = GraphMemory()
    return _gm
