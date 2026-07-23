"""Vector-backed memory with embedding-based similarity search.

Provides VectorMemory, a specialized memory backend that stores entries as
vector embeddings for fast similarity-based retrieval. Supports hybrid search
(combining vector cosine similarity with keyword TF-IDF), similarity threshold
filtering, batch operations, and configurable embedding backends.
"""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    Generic,
    List,
    Optional,
    Set,
    Tuple,
    TypeVar,
)

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryObserver,
    MemoryPriority,
    MemorySearchResult,
    MemoryStats,
    MemoryType,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


class VectorSearchMode(Enum):
    COSINE = "cosine"
    EUCLIDEAN = "euclidean"
    DOT_PRODUCT = "dot_product"


class HybridBlendStrategy(Enum):
    MAX = "max"
    AVERAGE = "average"
    WEIGHTED = "weighted"


@dataclass
class VectorMemoryConfig:
    embedding_dim: int = 1536
    similarity_threshold: float = 0.3
    max_indexed_entries: int = 50000
    search_mode: VectorSearchMode = VectorSearchMode.COSINE
    hybrid_blend: HybridBlendStrategy = HybridBlendStrategy.WEIGHTED
    vector_weight: float = 0.7
    keyword_weight: float = 0.3
    enable_caching: bool = True
    cache_ttl_seconds: float = 300.0
    max_cache_size: int = 1000
    batch_size: int = 100
    index_rebuild_interval: int = 1000


@dataclass
class VectorEntry:
    key: str
    content: str
    embedding: List[float]
    category: str = "default"
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    access_count: int = 0
    version: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "content": self.content,
            "category": self.category,
            "tags": list(self.tags),
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "access_count": self.access_count,
            "version": self.version,
        }


@dataclass
class SearchResult:
    entry: VectorEntry
    score: float
    vector_distance: float = 0.0
    keyword_score: float = 0.0
    explanation: str = ""


class KeywordIndex:
    """TF-IDF keyword index for hybrid search."""

    def __init__(self) -> None:
        self._index: Dict[str, Set[str]] = defaultdict(set)
        self._doc_freq: Dict[str, int] = defaultdict(int)
        self._total_docs: int = 0
        self._stop_words: Set[str] = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
            "have", "has", "had", "do", "does", "did", "will", "would", "could",
            "should", "may", "might", "shall", "can", "need", "dare", "ought",
            "to", "of", "in", "for", "on", "with", "at", "by", "from", "as",
            "into", "through", "during", "before", "after", "above", "below",
            "between", "out", "off", "over", "under", "again", "further", "then",
            "once", "here", "there", "when", "where", "why", "how", "all", "both",
            "each", "few", "more", "most", "other", "some", "such", "no", "nor",
            "not", "only", "own", "same", "so", "than", "too", "very", "just",
            "and", "but", "or", "if", "this", "that", "these", "those", "it",
        }

    def add(self, key: str, text: str) -> None:
        tokens = self._tokenize(text)
        for token in tokens:
            self._index[token].add(key)
            self._doc_freq[token] += 1
        self._total_docs += 1

    def remove(self, key: str, text: str) -> None:
        tokens = self._tokenize(text)
        for token in tokens:
            self._index[token].discard(key)
            self._doc_freq[token] = max(0, self._doc_freq[token] - 1)
        self._total_docs = max(0, self._total_docs - 1)

    def search(self, query: str, limit: int = 100) -> List[Tuple[str, float]]:
        tokens = self._tokenize(query)
        scores: Dict[str, float] = defaultdict(float)
        for token in tokens:
            if token not in self._index:
                continue
            df = self._doc_freq.get(token, 1)
            idf = math.log(max(1, self._total_docs) / max(1, df))
            for key in self._index[token]:
                scores[key] += idf
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return ranked[:limit]

    def clear(self) -> None:
        self._index.clear()
        self._doc_freq.clear()
        self._total_docs = 0

    def _tokenize(self, text: str) -> List[str]:
        import re
        text = text.lower()
        tokens = re.findall(r"[a-z0-9]+", text)
        return [t for t in tokens if t not in self._stop_words and len(t) > 1]


class EmbeddingCache:
    """LRU cache for embedding vectors."""

    def __init__(self, max_size: int = 1000, ttl_seconds: float = 300.0) -> None:
        self._cache: Dict[str, Tuple[List[float], float]] = {}
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._hits: int = 0
        self._misses: int = 0

    def get(self, key: str) -> Optional[List[float]]:
        with self._lock:
            if key in self._cache:
                embedding, ts = self._cache[key]
                if time.time() - ts < self._ttl:
                    self._hits += 1
                    return embedding
                del self._cache[key]
            self._misses += 1
            return None

    def put(self, key: str, embedding: List[float]) -> None:
        with self._lock:
            if len(self._cache) >= self._max_size:
                self._evict_oldest()
            self._cache[key] = (embedding, time.time())

    def _evict_oldest(self) -> None:
        if not self._cache:
            return
        oldest_key = min(self._cache, key=lambda k: self._cache[k][1])
        del self._cache[oldest_key]

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    @property
    def stats(self) -> Dict[str, Any]:
        total = self._hits + self._misses
        return {
            "size": len(self._cache),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": self._hits / total if total > 0 else 0.0,
        }


class VectorMemory(BaseMemory):
    """Vector-backed memory with embedding-based similarity search.

    Extends BaseMemory with vector embedding storage, cosine/euclidean/dot-product
    similarity search, hybrid vector+keyword search, similarity threshold filtering,
    and batch operations.

    Usage::

        vm = VectorMemory(embedding_fn=my_embed_fn)
        vm.store("doc1", "Python is great for ML", category="tech")
        results = vm.vector_search("machine learning", limit=5)
    """

    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        vector_config: Optional[VectorMemoryConfig] = None,
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
    ) -> None:
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.SEMANTIC,
                max_entries=50000,
                max_size_bytes=200 * 1024 * 1024,
                eviction_strategy=MemoryEvictionStrategy.LRU,
            )
        super().__init__(config)
        self._vector_config = vector_config or VectorMemoryConfig()
        self._embedding_fn = embedding_fn
        self._entries_map: Dict[str, VectorEntry] = {}
        self._category_index: Dict[str, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._keyword_index = KeywordIndex()
        self._embedding_cache = EmbeddingCache(
            max_size=self._vector_config.max_cache_size,
            ttl_seconds=self._vector_config.cache_ttl_seconds,
        )
        self._lock = threading.RLock()
        self._search_count: int = 0
        self._total_search_latency_ms: float = 0.0
        self._operations_since_rebuild: int = 0
        logger.info(
            "VectorMemory initialized (dim=%d, threshold=%.2f)",
            self._vector_config.embedding_dim,
            self._vector_config.similarity_threshold,
        )

    def _get_embedding(self, text: str) -> Optional[List[float]]:
        text_hash = hashlib.md5(text.encode()).hexdigest()
        if self._vector_config.enable_caching:
            cached = self._embedding_cache.get(text_hash)
            if cached is not None:
                return cached
        if self._embedding_fn is None:
            return None
        try:
            embedding = self._embedding_fn(text)
            if self._vector_config.enable_caching:
                self._embedding_cache.put(text_hash, embedding)
            return embedding
        except Exception as e:
            logger.warning("Embedding generation failed for '%s': %s", text[:50], e)
            return None

    def store(
        self,
        key: str,
        value: Any,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "",
        category: str = "default",
    ) -> MemoryEntry:
        content = str(value)
        embedding = self._get_embedding(content)
        with self._lock:
            vec_entry = VectorEntry(
                key=key,
                content=content,
                embedding=embedding or [],
                category=category,
                tags=tags or set(),
                metadata=metadata or {},
            )
            self._entries_map[key] = vec_entry
            self._category_index[category].add(key)
            for tag in vec_entry.tags:
                self._tag_index[tag].add(key)
            self._keyword_index.add(key, content)
            self._operations_since_rebuild += 1
        entry = super().store(
            key=key,
            value=value,
            priority=priority,
            ttl_seconds=ttl_seconds,
            tags=tags,
            metadata=metadata,
            source=source,
        )
        if self._operations_since_rebuild >= self._vector_config.index_rebuild_interval:
            self._rebuild_indexes()
        return entry

    def store_batch(
        self,
        entries: List[Tuple[str, Any, Dict[str, Any]]],
    ) -> List[MemoryEntry]:
        results: List[MemoryEntry] = []
        for key, value, props in entries:
            entry = self.store(
                key=key,
                value=value,
                priority=props.get("priority", MemoryPriority.NORMAL),
                tags=props.get("tags"),
                metadata=props.get("metadata"),
                category=props.get("category", "default"),
            )
            results.append(entry)
        logger.info("Batch stored %d entries", len(results))
        return results

    def retrieve(self, key: str) -> Optional[Any]:
        entry = super().retrieve(key)
        if entry is not None:
            vec_entry = self._entries_map.get(key)
            if vec_entry:
                vec_entry.access_count += 1
        return entry

    def vector_search(
        self,
        query: str,
        limit: int = 10,
        threshold: Optional[float] = None,
        category: Optional[str] = None,
        tags: Optional[Set[str]] = None,
    ) -> List[SearchResult]:
        start = time.time()
        threshold = threshold if threshold is not None else self._vector_config.similarity_threshold
        query_embedding = self._get_embedding(query)
        if query_embedding is None:
            logger.debug("No embedding for query, falling back to keyword search")
            return self._keyword_search(query, limit, category, tags)
        scored: List[SearchResult] = []
        with self._lock:
            for key, vec_entry in self._entries_map.items():
                if not vec_entry.embedding:
                    continue
                if category and vec_entry.category != category:
                    continue
                if tags and not vec_entry.tags.intersection(tags):
                    continue
                sim = self._compute_similarity(query_embedding, vec_entry.embedding)
                if sim >= threshold:
                    scored.append(SearchResult(
                        entry=vec_entry,
                        score=sim,
                        vector_distance=1.0 - sim,
                        explanation=f"cosine_sim={sim:.4f}",
                    ))
        scored.sort(key=lambda r: r.score, reverse=True)
        elapsed = (time.time() - start) * 1000
        self._search_count += 1
        self._total_search_latency_ms += elapsed
        logger.debug("Vector search: %d results in %.1fms", len(scored), elapsed)
        return scored[:limit]

    def keyword_search(
        self,
        query: str,
        limit: int = 10,
        category: Optional[str] = None,
        tags: Optional[Set[str]] = None,
    ) -> List[SearchResult]:
        kw_results = self._keyword_index.search(query, limit * 2)
        scored: List[SearchResult] = []
        for key, kw_score in kw_results:
            vec_entry = self._entries_map.get(key)
            if vec_entry is None:
                continue
            if category and vec_entry.category != category:
                continue
            if tags and not vec_entry.tags.intersection(tags):
                continue
            normalized = min(kw_score / 10.0, 1.0)
            scored.append(SearchResult(
                entry=vec_entry,
                score=normalized,
                keyword_score=normalized,
                explanation=f"keyword_score={normalized:.4f}",
            ))
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:limit]

    def hybrid_search(
        self,
        query: str,
        limit: int = 10,
        threshold: Optional[float] = None,
        category: Optional[str] = None,
        tags: Optional[Set[str]] = None,
        vector_weight: Optional[float] = None,
        keyword_weight: Optional[float] = None,
    ) -> List[SearchResult]:
        start = time.time()
        vw = vector_weight if vector_weight is not None else self._vector_config.vector_weight
        kw = keyword_weight if keyword_weight is not None else self._vector_config.keyword_weight
        total_weight = vw + kw
        if total_weight > 0:
            vw /= total_weight
            kw /= total_weight

        threshold = threshold if threshold is not None else self._vector_config.similarity_threshold
        query_embedding = self._get_embedding(query)
        kw_raw = self._keyword_index.search(query, limit * 3)
        kw_scores: Dict[str, float] = {}
        for key, score in kw_raw:
            kw_scores[key] = min(score / 10.0, 1.0)

        vec_scores: Dict[str, float] = {}
        if query_embedding is not None:
            with self._lock:
                for key, vec_entry in self._entries_map.items():
                    if not vec_entry.embedding:
                        continue
                    sim = self._compute_similarity(query_embedding, vec_entry.embedding)
                    vec_scores[key] = sim

        all_keys = set(vec_scores.keys()) | set(kw_scores.keys())
        blended: List[SearchResult] = []
        for key in all_keys:
            vec_entry = self._entries_map.get(key)
            if vec_entry is None:
                continue
            if category and vec_entry.category != category:
                continue
            if tags and not vec_entry.tags.intersection(tags):
                continue
            vs = vec_scores.get(key, 0.0)
            ks = kw_scores.get(key, 0.0)
            strategy = self._vector_config.hybrid_blend
            if strategy == HybridBlendStrategy.MAX:
                final_score = max(vs, ks)
            elif strategy == HybridBlendStrategy.AVERAGE:
                final_score = (vs + ks) / 2.0
            else:
                final_score = vs * vw + ks * kw
            if final_score >= threshold:
                blended.append(SearchResult(
                    entry=vec_entry,
                    score=final_score,
                    vector_distance=1.0 - vs,
                    keyword_score=ks,
                    explanation=f"vec={vs:.3f} kw={ks:.3f} blended={final_score:.3f}",
                ))
        blended.sort(key=lambda r: r.score, reverse=True)
        elapsed = (time.time() - start) * 1000
        self._search_count += 1
        self._total_search_latency_ms += elapsed
        logger.debug("Hybrid search: %d results in %.1fms", len(blended), elapsed)
        return blended[:limit]

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
    ) -> List[MemorySearchResult]:
        hybrid_results = self.hybrid_search(query, limit=limit, tags=tags)
        results: List[MemorySearchResult] = []
        for sr in hybrid_results:
            base_entry = MemoryEntry(
                key=f"vec:{sr.entry.key}",
                value=sr.entry.to_dict(),
                memory_type=MemoryType.SEMANTIC,
                priority=MemoryPriority.NORMAL,
            )
            results.append(MemorySearchResult(
                entry=base_entry,
                score=sr.score,
                distance=sr.vector_distance,
                explanation=sr.explanation,
            ))
        return results

    def update_entry(
        self,
        key: str,
        content: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[VectorEntry]:
        with self._lock:
            vec_entry = self._entries_map.get(key)
            if vec_entry is None:
                return None
            if content is not None:
                self._keyword_index.remove(key, vec_entry.content)
                vec_entry.content = content
                vec_entry.embedding = self._get_embedding(content) or vec_entry.embedding
                self._keyword_index.add(key, content)
            if category is not None:
                self._category_index[vec_entry.category].discard(key)
                vec_entry.category = category
                self._category_index[category].add(key)
            if tags is not None:
                for old_tag in vec_entry.tags:
                    self._tag_index[old_tag].discard(key)
                vec_entry.tags = tags
                for tag in tags:
                    self._tag_index[tag].add(key)
            if metadata is not None:
                vec_entry.metadata.update(metadata)
            vec_entry.version += 1
            vec_entry.updated_at = datetime.utcnow()
            self._operations_since_rebuild += 1
        return vec_entry

    def delete(self, key: str) -> bool:
        with self._lock:
            vec_entry = self._entries_map.pop(key, None)
            if vec_entry is None:
                return False
            self._category_index[vec_entry.category].discard(key)
            for tag in vec_entry.tags:
                self._tag_index[tag].discard(key)
            self._keyword_index.remove(key, vec_entry.content)
        return super().delete(key)

    def batch_delete(self, keys: List[str]) -> int:
        count = 0
        for key in keys:
            if self.delete(key):
                count += 1
        logger.info("Batch deleted %d entries", count)
        return count

    def search_by_category(self, category: str, limit: int = 50) -> List[VectorEntry]:
        keys = self._category_index.get(category, set())
        entries = [self._entries_map[k] for k in keys if k in self._entries_map]
        entries.sort(key=lambda e: e.access_count, reverse=True)
        return entries[:limit]

    def search_by_tag(self, tag: str, limit: int = 50) -> List[VectorEntry]:
        keys = self._tag_index.get(tag, set())
        entries = [self._entries_map[k] for k in keys if k in self._entries_map]
        entries.sort(key=lambda e: e.access_count, reverse=True)
        return entries[:limit]

    def list_categories(self) -> List[str]:
        return list(self._category_index.keys())

    def list_tags(self) -> List[str]:
        return list(self._tag_index.keys())

    def _compute_similarity(self, a: List[float], b: List[float]) -> float:
        if len(a) != len(b) or not a:
            return 0.0
        mode = self._vector_config.search_mode
        if mode == VectorSearchMode.COSINE:
            return self._cosine_similarity(a, b)
        elif mode == VectorSearchMode.EUCLIDEAN:
            return self._euclidean_similarity(a, b)
        elif mode == VectorSearchMode.DOT_PRODUCT:
            return self._dot_product_similarity(a, b)
        return 0.0

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return max(0.0, dot / (norm_a * norm_b))

    @staticmethod
    def _euclidean_similarity(a: List[float], b: List[float]) -> float:
        dist = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))
        return 1.0 / (1.0 + dist)

    @staticmethod
    def _dot_product_similarity(a: List[float], b: List[float]) -> float:
        raw = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return max(0.0, raw / (norm_a * norm_b))

    def _rebuild_indexes(self) -> None:
        with self._lock:
            logger.info("Rebuilding vector indexes (%d entries)", len(self._entries_map))
            self._keyword_index.clear()
            for key, vec_entry in self._entries_map.items():
                self._keyword_index.add(key, vec_entry.content)
            self._operations_since_rebuild = 0
        logger.info("Index rebuild complete")

    def get_search_stats(self) -> Dict[str, Any]:
        avg_latency = (
            self._total_search_latency_ms / self._search_count
            if self._search_count > 0
            else 0.0
        )
        return {
            "total_searches": self._search_count,
            "avg_latency_ms": round(avg_latency, 2),
            "total_entries": len(self._entries_map),
            "categories": len(self._category_index),
            "tags": len(self._tag_index),
            "embedding_cache": self._embedding_cache.stats,
            "search_mode": self._vector_config.search_mode.value,
        }

    def _compute_stats(self) -> MemoryStats:
        stats = MemoryStats()
        stats.total_entries = len(self._entries_map)
        stats.entries_by_type = {
            cat: len(keys) for cat, keys in self._category_index.items()
        }
        stats.total_size_bytes = self.size_bytes()
        return stats

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["vector_entries"] = {
            k: e.to_dict() for k, e in self._entries_map.items()
        }
        base["categories"] = list(self._category_index.keys())
        base["search_stats"] = self.get_search_stats()
        base["vector_config"] = {
            "embedding_dim": self._vector_config.embedding_dim,
            "similarity_threshold": self._vector_config.similarity_threshold,
            "search_mode": self._vector_config.search_mode.value,
            "hybrid_blend": self._vector_config.hybrid_blend.value,
        }
        return base

    def __repr__(self) -> str:
        return (
            f"VectorMemory("
            f"entries={len(self._entries_map)}, "
            f"categories={len(self._category_index)}, "
            f"searches={self._search_count})"
        )
