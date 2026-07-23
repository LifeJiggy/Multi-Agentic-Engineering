"""
Vector Store Backend for Semantic Memory.

Provides vector-based semantic memory storage with similarity search,
indexing, and integration with embedding generators.
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .store import (
    MemoryEntry,
    MemoryPriority,
    MemoryQuery,
    MemoryStore,
    MemoryType,
    SearchResult,
)

logger = logging.getLogger(__name__)


class IndexType(Enum):
    """Types of vector index structures."""
    FLAT = auto()
    IVF = auto()
    HNSW = auto()


@dataclass
class VectorStoreConfig:
    """Configuration for the vector memory store."""
    dimensions: int = 384
    index_type: IndexType = IndexType.FLAT
    max_entries: int = 100000
    similarity_metric: str = "cosine"
    ef_construction: int = 200
    m_neighbors: int = 16
    n_lists: int = 100
    n_probe: int = 10


class FlatVectorIndex:
    """Simple flat vector index with brute-force search."""

    def __init__(self, dimensions: int) -> None:
        self._dimensions = dimensions
        self._vectors: Dict[str, List[float]] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}

    def add(self, vector_id: str, vector: List[float], metadata: Dict[str, Any] | None = None) -> None:
        if len(vector) != self._dimensions:
            raise ValueError(f"Vector dimension mismatch: expected {self._dimensions}, got {len(vector)}")
        self._vectors[vector_id] = vector
        self._metadata[vector_id] = metadata or {}

    def remove(self, vector_id: str) -> bool:
        if vector_id in self._vectors:
            del self._vectors[vector_id]
            self._metadata.pop(vector_id, None)
            return True
        return False

    def search(
        self,
        query_vector: List[float],
        top_k: int = 10,
        metric: str = "cosine",
        filter_fn: Callable[[str, Dict[str, Any]], bool] | None = None,
    ) -> List[Tuple[str, float, Dict[str, Any]]]:
        if len(query_vector) != self._dimensions:
            raise ValueError("Query vector dimension mismatch")

        scores: List[Tuple[str, float, Dict[str, Any]]] = []
        for vid, vector in self._vectors.items():
            meta = self._metadata.get(vid, {})
            if filter_fn and not filter_fn(vid, meta):
                continue
            if metric == "cosine":
                sim = self._cosine_similarity(query_vector, vector)
            elif metric == "l2":
                sim = -self._l2_distance(query_vector, vector)
            elif metric == "dot":
                sim = self._dot_product(query_vector, vector)
            else:
                sim = self._cosine_similarity(query_vector, vector)
            scores.append((vid, sim, meta))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def _cosine_similarity(self, a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _l2_distance(self, a: List[float], b: List[float]) -> float:
        return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))

    def _dot_product(self, a: List[float], b: List[float]) -> float:
        return sum(x * y for x, y in zip(a, b))

    def __len__(self) -> int:
        return len(self._vectors)

    def clear(self) -> int:
        count = len(self._vectors)
        self._vectors.clear()
        self._metadata.clear()
        return count

    def get(self, vector_id: str) -> List[float] | None:
        return self._vectors.get(vector_id)


class HNSWVectorIndex:
    """Approximate nearest neighbor index using HNSW-like structure."""

    def __init__(self, dimensions: int, m: int = 16, ef_construction: int = 200) -> None:
        self._dimensions = dimensions
        self._m = m
        self._ef_construction = ef_construction
        self._vectors: Dict[str, List[float]] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._layers: List[Dict[str, List[str]]] = [{}]
        self._flat_index = FlatVectorIndex(dimensions)
        self._entry_point: str | None = None

    def add(self, vector_id: str, vector: List[float], metadata: Dict[str, Any] | None = None) -> None:
        self._vectors[vector_id] = vector
        self._metadata[vector_id] = metadata or {}
        self._flat_index.add(vector_id, vector, metadata)

        if self._entry_point is None:
            self._entry_point = vector_id

        layer = min(
            int(math.log(len(self._vectors)) / math.log(self._m)) + 1,
            len(self._layers),
        )
        while len(self._layers) <= layer:
            self._layers.append({})
        self._layers[layer][vector_id] = []

        if self._entry_point and self._entry_point != vector_id:
            entry_vec = self._vectors.get(self._entry_point)
            if entry_vec:
                dist = self._flat_index._cosine_similarity(vector, entry_vec)
                if vector_id not in self._layers[layer]:
                    self._layers[layer][vector_id] = []
                self._layers[layer][vector_id].append(self._entry_point)

    def remove(self, vector_id: str) -> bool:
        if vector_id in self._vectors:
            del self._vectors[vector_id]
            self._metadata.pop(vector_id, None)
            self._flat_index.remove(vector_id)
            for layer in self._layers:
                layer.pop(vector_id, None)
                for nid, neighbors in layer.items():
                    if vector_id in neighbors:
                        neighbors.remove(vector_id)
            return True
        return False

    def search(
        self,
        query_vector: List[float],
        top_k: int = 10,
        metric: str = "cosine",
        filter_fn: Callable[[str, Dict[str, Any]], bool] | None = None,
    ) -> List[Tuple[str, float, Dict[str, Any]]]:
        return self._flat_index.search(query_vector, top_k, metric, filter_fn)

    def __len__(self) -> int:
        return len(self._vectors)

    def clear(self) -> int:
        count = len(self._vectors)
        self._vectors.clear()
        self._metadata.clear()
        self._layers.clear()
        self._layers = [{}]
        self._entry_point = None
        self._flat_index.clear()
        return count

    def get(self, vector_id: str) -> List[float] | None:
        return self._vectors.get(vector_id)


class VectorMemoryStore(MemoryStore):
    """
    Vector-based semantic memory store.

    Provides similarity search over memory entries using vector embeddings
    with configurable index types and similarity metrics.
    """

    def __init__(
        self,
        config: VectorStoreConfig | None = None,
        embedder: Any = None,
    ) -> None:
        self._config = config or VectorStoreConfig()
        self._embedder = embedder
        self._entries: Dict[str, MemoryEntry] = {}

        if self._config.index_type == IndexType.HNSW:
            self._index = HNSWVectorIndex(
                self._config.dimensions,
                self._config.m_neighbors,
                self._config.ef_construction,
            )
        else:
            self._index = FlatVectorIndex(self._config.dimensions)

        self._type_index: Dict[MemoryType, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._operation_count = 0
        logger.info(
            "VectorMemoryStore initialized: dims=%d, index=%s, max=%d",
            self._config.dimensions,
            self._config.index_type.name,
            self._config.max_entries,
        )

    @property
    def config(self) -> VectorStoreConfig:
        return self._config

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_entries": len(self._entries),
            "index_size": len(self._index),
            "dimensions": self._config.dimensions,
            "index_type": self._config.index_type.name,
            "operations": self._operation_count,
        }

    def _ensure_embedding(self, entry: MemoryEntry) -> List[float]:
        if entry.embedding:
            if len(entry.embedding) == self._config.dimensions:
                return entry.embedding
            if len(entry.embedding) > self._config.dimensions:
                return entry.embedding[: self._config.dimensions]
            padded = entry.embedding + [0.0] * (self._config.dimensions - len(entry.embedding))
            return padded

        if self._embedder:
            try:
                result = self._embedder.generate(entry.content)
                if hasattr(result, "embeddings") and result.embeddings:
                    return result.embeddings[0]
                if isinstance(result, list) and result:
                    return result
            except Exception:
                logger.warning("Embedding generation failed for entry %s", entry.entry_id)

        return self._hash_embed(entry.content)

    def _hash_embed(self, text: str) -> List[float]:
        import hashlib
        h = hashlib.sha256(text.encode()).digest()
        raw = [b / 255.0 for b in h]
        while len(raw) < self._config.dimensions:
            raw.extend(raw)
        embedding = raw[: self._config.dimensions]
        norm = math.sqrt(sum(x * x for x in embedding))
        if norm > 0:
            embedding = [x / norm for x in embedding]
        return embedding

    def store(self, entry: MemoryEntry) -> str:
        if len(self._entries) >= self._config.max_entries:
            self._evict_oldest(max(1, self._config.max_entries // 20))

        embedding = self._ensure_embedding(entry)
        entry.embedding = embedding

        self._entries[entry.entry_id] = entry
        self._type_index[entry.memory_type].add(entry.entry_id)
        for tag in entry.tags:
            self._tag_index[tag].add(entry.entry_id)

        meta = {
            "entry_id": entry.entry_id,
            "memory_type": entry.memory_type.name,
            "source": entry.source,
            "tags": list(entry.tags),
        }
        self._index.add(entry.entry_id, embedding, meta)
        self._operation_count += 1
        return entry.entry_id

    def retrieve(self, entry_id: str) -> MemoryEntry | None:
        entry = self._entries.get(entry_id)
        if entry:
            entry.access()
        return entry

    def update(self, entry: MemoryEntry) -> bool:
        if entry.entry_id not in self._entries:
            return False
        self._index.remove(entry.entry_id)
        self._type_index[entry.memory_type].discard(entry.entry_id)
        for tag in entry.tags:
            self._tag_index[tag].discard(entry.entry_id)

        embedding = self._ensure_embedding(entry)
        entry.embedding = embedding
        self._entries[entry.entry_id] = entry
        self._type_index[entry.memory_type].add(entry.entry_id)
        for tag in entry.tags:
            self._tag_index[tag].add(entry.entry_id)

        meta = {
            "entry_id": entry.entry_id,
            "memory_type": entry.memory_type.name,
            "source": entry.source,
            "tags": list(entry.tags),
        }
        self._index.add(entry.entry_id, embedding, meta)
        self._operation_count += 1
        return True

    def delete(self, entry_id: str) -> bool:
        entry = self._entries.pop(entry_id, None)
        if not entry:
            return False
        self._index.remove(entry_id)
        self._type_index[entry.memory_type].discard(entry_id)
        for tag in entry.tags:
            self._tag_index[tag].discard(entry_id)
        self._operation_count += 1
        return True

    def search(self, query: MemoryQuery) -> List[SearchResult]:
        if query.embedding:
            query_vector = query.embedding
        elif query.text and self._embedder:
            try:
                result = self._embedder.generate(query.text)
                if hasattr(result, "embeddings") and result.embeddings:
                    query_vector = result.embeddings[0]
                else:
                    query_vector = self._hash_embed(query.text)
            except Exception:
                query_vector = self._hash_embed(query.text)
        elif query.text:
            query_vector = self._hash_embed(query.text)
        else:
            return self._filter_search(query)

        def filter_fn(vid: str, meta: Dict[str, Any]) -> bool:
            entry = self._entries.get(vid)
            if not entry:
                return False
            if entry.is_expired and not query.include_expired:
                return False
            if query.memory_type and entry.memory_type != query.memory_type:
                return False
            if query.source and entry.source != query.source:
                return False
            if entry.confidence < query.min_confidence:
                return False
            if query.tags and not (query.tags & entry.tags):
                return False
            return True

        try:
            raw_results = self._index.search(
                query_vector, query.limit * 2, self._config.similarity_metric, filter_fn
            )
        except Exception as e:
            logger.warning("Vector search failed: %s, falling back to filter search", e)
            return self._filter_search(query)

        results: List[SearchResult] = []
        seen: Set[str] = set()
        for vid, score, meta in raw_results:
            if vid in seen:
                continue
            seen.add(vid)
            entry = self._entries.get(vid)
            if not entry:
                continue
            entry.access()
            results.append(SearchResult(
                entry=entry,
                score=score,
                match_type="vector",
                explanation=f"cosine_similarity={score:.4f}",
            ))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[: query.limit]

    def _filter_search(self, query: MemoryQuery) -> List[SearchResult]:
        candidates: List[MemoryEntry] = []
        for entry in self._entries.values():
            if query.memory_type and entry.memory_type != query.memory_type:
                continue
            if query.source and entry.source != query.source:
                continue
            if entry.confidence < query.min_confidence:
                continue
            if query.tags and not (query.tags & entry.tags):
                continue
            if entry.is_expired and not query.include_expired:
                continue
            candidates.append(entry)

        candidates.sort(key=lambda e: e.effective_priority(), reverse=True)
        return [
            SearchResult(entry=e, score=e.effective_priority(), match_type="filter")
            for e in candidates[:query.limit]
        ]

    def list_all(
        self,
        memory_type: MemoryType | None = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        if memory_type:
            ids = self._type_index.get(memory_type, set())
            entries = [self._entries[eid] for eid in ids if eid in self._entries]
        else:
            entries = list(self._entries.values())
        entries.sort(key=lambda e: e.effective_priority(), reverse=True)
        return entries[:limit]

    def count(self, memory_type: MemoryType | None = None) -> int:
        if memory_type:
            return len(self._type_index.get(memory_type, set()))
        return len(self._entries)

    def clear(self, memory_type: MemoryType | None = None) -> int:
        if memory_type:
            ids = list(self._type_index.get(memory_type, set()))
            for entry_id in ids:
                self.delete(entry_id)
            return len(ids)
        count = len(self._entries)
        self._entries.clear()
        self._index.clear()
        self._type_index.clear()
        self._tag_index.clear()
        return count

    def get_stats(self) -> Dict[str, Any]:
        type_dist = {mt.name: len(ids) for mt, ids in self._type_index.items() if ids}
        return {
            "total_entries": len(self._entries),
            "index_size": len(self._index),
            "dimensions": self._config.dimensions,
            "index_type": self._config.index_type.name,
            "similarity_metric": self._config.similarity_metric,
            "type_distribution": type_dist,
            "operations": self._operation_count,
        }

    def search_similar(
        self,
        entry_id: str,
        top_k: int = 5,
        min_score: float = 0.5,
    ) -> List[SearchResult]:
        entry = self._entries.get(entry_id)
        if not entry or not entry.embedding:
            return []
        query = MemoryQuery(
            embedding=entry.embedding,
            limit=top_k,
            min_confidence=min_score,
        )
        results = self.search(query)
        return [r for r in results if r.entry.entry_id != entry_id]

    def _evict_oldest(self, count: int) -> int:
        entries = sorted(self._entries.values(), key=lambda e: e.last_accessed)
        evicted = 0
        for entry in entries[:count]:
            self.delete(entry.entry_id)
            evicted += 1
        return evicted

    def find_nearest(
        self, vector: List[float], top_k: int = 5
    ) -> List[Tuple[str, float]]:
        results = self._index.search(vector, top_k, self._config.similarity_metric)
        return [(vid, score) for vid, score, _ in results]

    def get_embedding(self, entry_id: str) -> List[float] | None:
        entry = self._entries.get(entry_id)
        return entry.embedding if entry else None

    def bulk_store(self, entries: List[MemoryEntry]) -> List[str]:
        return [self.store(entry) for entry in entries]

    def refresh_embeddings(self) -> int:
        refreshed = 0
        for entry in self._entries.values():
            embedding = self._ensure_embedding(entry)
            if embedding != entry.embedding:
                entry.embedding = embedding
                meta = {
                    "entry_id": entry.entry_id,
                    "memory_type": entry.memory_type.name,
                    "source": entry.source,
                    "tags": list(entry.tags),
                }
                self._index.remove(entry.entry_id)
                self._index.add(entry.entry_id, embedding, meta)
                refreshed += 1
        return refreshed
