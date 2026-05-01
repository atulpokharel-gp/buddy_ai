"""Vector memory using ChromaDB (local persistent)."""
from __future__ import annotations
from typing import Any

from backend.config import get_settings

try:
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    HAS_CHROMA = True
except ImportError:
    HAS_CHROMA = False
    chromadb = None  # type: ignore


class VectorMemory:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._client = None
        self._coll = None

    def start(self) -> None:
        if not HAS_CHROMA:
            return
        self._client = chromadb.PersistentClient(
            path=str(self.settings.vector_store_path),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._coll = self._client.get_or_create_collection("localbuddy_memory")

    @property
    def available(self) -> bool:
        return HAS_CHROMA and self._coll is not None

    def add(self, doc_id: str, text: str, metadata: dict[str, Any] | None = None) -> None:
        if not self.available:
            return
        self._coll.upsert(  # type: ignore
            ids=[doc_id], documents=[text], metadatas=[metadata or {}]
        )

    def search(self, query: str, n: int = 5, where: dict | None = None) -> list[dict[str, Any]]:
        if not self.available:
            return []
        res = self._coll.query(  # type: ignore
            query_texts=[query], n_results=n, where=where,
        )
        out = []
        for i, doc in enumerate(res.get("documents", [[]])[0]):
            out.append({
                "id": res.get("ids", [[]])[0][i],
                "document": doc,
                "metadata": res.get("metadatas", [[]])[0][i],
                "distance": res.get("distances", [[]])[0][i] if res.get("distances") else None,
            })
        return out

    def delete(self, doc_id: str) -> None:
        if not self.available:
            return
        self._coll.delete(ids=[doc_id])  # type: ignore

    def count(self) -> int:
        if not self.available:
            return 0
        return self._coll.count()  # type: ignore


_vm: VectorMemory | None = None


def get_vector_memory() -> VectorMemory:
    global _vm
    if _vm is None:
        _vm = VectorMemory()
    return _vm
