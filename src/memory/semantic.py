"""Semantic memory — vector-backed knowledge store.

Semantic memory stores facts, concepts, and knowledge as vector embeddings
for similarity-based retrieval. Supports multiple embedding backends, hybrid
search (vector + keyword), and automatic knowledge consolidation.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryPriority,
    MemorySearchResult,
    MemoryType,
)

logger = logging.getLogger(__name__)


class EmbeddingBackend(Enum):
    OPENAI = "openai"
    LOCAL = "local"
    CACHE = "cache"


class SearchMode(Enum):
    VECTOR = "vector"
    KEYWORD = "keyword"
    HYBRID = "hybrid"


@dataclass
class SemanticEntry:
    key: str
    content: str
    category: str
    source: str
    confidence: float = 1.0
    access_count: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    embedding: Optional[List[float]] = None
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    related_keys: List[str] = field(default_factory=list)
    version: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "content": self.content,
            "category": self.category,
            "source": self.source,
            "confidence": self.confidence,
            "access_count": self.access_count,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "tags": list(self.tags),
            "metadata": self.metadata,
            "related_keys": self.related_keys,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SemanticEntry:
        return cls(
            key=data["key"],
            content=data["content"],
            category=data.get("category", "general"),
            source=data.get("source", ""),
            confidence=data.get("confidence", 1.0),
            access_count=data.get("access_count", 0),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            tags=set(data.get("tags", [])),
            metadata=data.get("metadata", {}),
            related_keys=data.get("related_keys", []),
            version=data.get("version", 1),
        )


@dataclass
class SemanticStats:
    total_entries: int = 0
    entries_by_category: Dict[str, int] = field(default_factory=dict)
    avg_confidence: float = 0.0
    total_searches: int = 0
    avg_search_results: float = 0.0
    cache_hits: int = 0
    cache_misses: int = 0
    embedding_count: int = 0
    avg_embedding_dim: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_entries": self.total_entries,
            "entries_by_category": self.entries_by_category,
            "avg_confidence": self.avg_confidence,
            "total_searches": self.total_searches,
            "avg_search_results": self.avg_search_results,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "embedding_count": self.embedding_count,
            "avg_embedding_dim": self.avg_embedding_dim,
        }


class KeywordIndex:
    def __init__(self) -> None:
        self._index: Dict[str, Set[str]] = defaultdict(set)
        self._doc_count: Dict[str, int] = defaultdict(int)
        self._total_docs: int = 0

    def add(self, key: str, text: str) -> None:
        tokens = self._tokenize(text)
        for token in tokens:
            self._index[token].add(key)
            self._doc_count[token] += 1
        self._total_docs += 1

    def remove(self, key: str, text: str) -> None:
        tokens = self._tokenize(text)
        for token in tokens:
            self._index[token].discard(key)
            self._doc_count[token] = max(0, self._doc_count[token] - 1)
        self._total_docs = max(0, self._total_docs - 1)

    def search(self, query: str, limit: int = 100) -> List[Tuple[str, float]]:
        tokens = self._tokenize(query)
        scores: Dict[str, float] = defaultdict(float)
        for token in tokens:
            if token not in self._index:
                continue
            df = self._doc_count.get(token, 1)
            idf = math.log(max(1, self._total_docs) / max(1, df))
            for key in self._index[token]:
                scores[key] += idf
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return ranked[:limit]

    def _tokenize(self, text: str) -> List[str]:
        import re
        text = text.lower()
        tokens = re.findall(r"[a-z0-9]+", text)
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
            "have", "has", "had", "do", "does", "did", "will", "would", "could",
            "should", "may", "might", "shall", "can", "need", "dare", "ought",
            "used", "to", "of", "in", "for", "on", "with", "at", "by", "from",
            "as", "into", "through", "during", "before", "after", "above", "below",
            "between", "out", "off", "over", "under", "again", "further", "then",
            "once", "here", "there", "when", "where", "why", "how", "all", "both",
            "each", "few", "more", "most", "other", "some", "such", "no", "nor",
            "not", "only", "own", "same", "so", "than", "too", "very", "just",
            "and", "but", "or", "if", "this", "that", "these", "those", "it",
        }
        return [t for t in tokens if t not in stop_words and len(t) > 1]

    def clear(self) -> None:
        self._index.clear()
        self._doc_count.clear()
        self._total_docs = 0


class SemanticMemory(BaseMemory):
    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
        embedding_dim: int = 1536,
        enable_keyword_search: bool = True,
    ):
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.SEMANTIC,
                max_entries=10000,
                max_size_bytes=100 * 1024 * 1024,
                enable_embeddings=True,
                embedding_dimensions=embedding_dim,
                eviction_strategy=MemoryEvictionStrategy.LRU,
            )
        super().__init__(config)
        self._entries_map: Dict[str, SemanticEntry] = {}
        self._category_index: Dict[str, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._source_index: Dict[str, Set[str]] = defaultdict(set)
        self._embedding_fn = embedding_fn
        self._embedding_dim = embedding_dim
        self._keyword_index = KeywordIndex() if enable_keyword_search else None
        self._embedding_cache: Dict[str, List[float]] = {}
        self._search_count: int = 0
        self._search_result_counts: List[int] = []

    def _get_embedding(self, text: str) -> Optional[List[float]]:
        text_hash = hashlib.md5(text.encode()).hexdigest()
        if text_hash in self._embedding_cache:
            return self._embedding_cache[text_hash]
        if self._embedding_fn is None:
            return None
        try:
            embedding = self._embedding_fn(text)
            self._embedding_cache[text_hash] = embedding
            return embedding
        except Exception as e:
            logger.warning("Embedding generation failed for '%s': %s", text[:50], e)
            return None

    def store_knowledge(
        self,
        key: str,
        content: str,
        category: str = "general",
        source: str = "",
        confidence: float = 1.0,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SemanticEntry:
        embedding = self._get_embedding(content)
        entry = SemanticEntry(
            key=key,
            content=content,
            category=category,
            source=source,
            confidence=confidence,
            tags=tags or set(),
            metadata=metadata or {},
            embedding=embedding,
        )
        self._entries_map[key] = entry
        self._category_index[category].add(key)
        for tag in entry.tags:
            self._tag_index[tag].add(key)
        if source:
            self._source_index[source].add(key)
        if self._keyword_index:
            self._keyword_index.add(key, content)
        self.store(
            key=f"semantic:{key}",
            value=entry.to_dict(),
            priority=MemoryPriority.HIGH if confidence > 0.8 else MemoryPriority.NORMAL,
            tags=entry.tags,
            metadata={"type": "semantic", "category": category},
        )
        return entry

    def retrieve_knowledge(self, key: str) -> Optional[SemanticEntry]:
        entry = self._entries_map.get(key)
        if entry:
            entry.access_count += 1
            entry.updated_at = datetime.utcnow()
        return entry

    def update_knowledge(
        self,
        key: str,
        content: Optional[str] = None,
        category: Optional[str] = None,
        confidence: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[SemanticEntry]:
        entry = self._entries_map.get(key)
        if entry is None:
            return None
        old_category = entry.category
        if content is not None:
            if self._keyword_index:
                self._keyword_index.remove(key, entry.content)
            entry.content = content
            entry.embedding = self._get_embedding(content)
            if self._keyword_index:
                self._keyword_index.add(key, content)
        if category is not None:
            self._category_index[old_category].discard(key)
            entry.category = category
            self._category_index[category].add(key)
        if confidence is not None:
            entry.confidence = confidence
        if tags is not None:
            for old_tag in entry.tags:
                self._tag_index[old_tag].discard(key)
            entry.tags = tags
            for tag in tags:
                self._tag_index[tag].add(key)
        if metadata is not None:
            entry.metadata.update(metadata)
        entry.version += 1
        entry.updated_at = datetime.utcnow()
        self._update_base_entry(entry)
        return entry

    def delete_knowledge(self, key: str) -> bool:
        entry = self._entries_map.pop(key, None)
        if entry is None:
            return False
        self._category_index[entry.category].discard(key)
        for tag in entry.tags:
            self._tag_index[tag].discard(key)
        if entry.source:
            self._source_index[entry.source].discard(key)
        if self._keyword_index:
            self._keyword_index.remove(key, entry.content)
        self.delete(f"semantic:{key}")
        return True

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
        mode: SearchMode = SearchMode.HYBRID,
        category: Optional[str] = None,
        min_confidence: float = 0.0,
    ) -> List[MemorySearchResult]:
        self._search_count += 1
        results: Dict[str, float] = {}
        if mode in (SearchMode.VECTOR, SearchMode.HYBRID):
            vector_results = self._vector_search(query, limit * 2)
            for key, score in vector_results:
                results[key] = max(results.get(key, 0), score)
        if mode in (SearchMode.KEYWORD, SearchMode.HYBRID) and self._keyword_index:
            keyword_results = self._keyword_index.search(query, limit * 2)
            for key, score in keyword_results:
                normalized = min(score / 10.0, 1.0)
                if mode == SearchMode.HYBRID:
                    existing = results.get(key, 0)
                    results[key] = max(existing, normalized)
                else:
                    results[key] = max(results.get(key, 0), normalized)
        final_results: List[MemorySearchResult] = []
        for key, score in results.items():
            entry = self._entries_map.get(key)
            if entry is None:
                continue
            if entry.confidence < min_confidence:
                continue
            if category and entry.category != category:
                continue
            if tags and not entry.tags.intersection(tags):
                continue
            base_entry = MemoryEntry(
                key=f"semantic:{key}",
                value=entry.to_dict(),
                memory_type=MemoryType.SEMANTIC,
                priority=MemoryPriority.HIGH if entry.confidence > 0.8 else MemoryPriority.NORMAL,
            )
            final_results.append(MemorySearchResult(entry=base_entry, score=score))
        final_results.sort(key=lambda r: r.score, reverse=True)
        self._search_result_counts.append(len(final_results))
        return final_results[:limit]

    def _vector_search(self, query: str, limit: int) -> List[Tuple[str, float]]:
        query_embedding = self._get_embedding(query)
        if query_embedding is None:
            return []
        scored: List[Tuple[str, float]] = []
        for key, entry in self._entries_map.items():
            if entry.embedding is None:
                continue
            sim = self._cosine_similarity(query_embedding, entry.embedding)
            scored.append((key, sim))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:limit]

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def search_by_category(self, category: str, limit: int = 50) -> List[SemanticEntry]:
        keys = self._category_index.get(category, set())
        entries = [self._entries_map[k] for k in keys if k in self._entries_map]
        entries.sort(key=lambda e: e.confidence, reverse=True)
        return entries[:limit]

    def search_by_tag(self, tag: str, limit: int = 50) -> List[SemanticEntry]:
        keys = self._tag_index.get(tag, set())
        entries = [self._entries_map[k] for k in keys if k in self._entries_map]
        entries.sort(key=lambda e: e.access_count, reverse=True)
        return entries[:limit]

    def search_by_source(self, source: str, limit: int = 50) -> List[SemanticEntry]:
        keys = self._source_index.get(source, set())
        entries = [self._entries_map[k] for k in keys if k in self._entries_map]
        return entries[:limit]

    def get_related(self, key: str, max_depth: int = 2) -> List[SemanticEntry]:
        visited: Set[str] = set()
        result: List[SemanticEntry] = []
        queue: List[Tuple[str, int]] = [(key, 0)]
        while queue:
            current_key, depth = queue.pop(0)
            if current_key in visited or depth > max_depth:
                continue
            visited.add(current_key)
            entry = self._entries_map.get(current_key)
            if entry and current_key != key:
                result.append(entry)
            if entry:
                for related_key in entry.related_keys:
                    if related_key not in visited:
                        queue.append((related_key, depth + 1))
        return result

    def add_relation(self, key_a: str, key_b: str) -> bool:
        entry_a = self._entries_map.get(key_a)
        entry_b = self._entries_map.get(key_b)
        if entry_a is None or entry_b is None:
            return False
        if key_b not in entry_a.related_keys:
            entry_a.related_keys.append(key_b)
        if key_a not in entry_b.related_keys:
            entry_b.related_keys.append(key_a)
        return True

    def list_categories(self) -> List[str]:
        return list(self._category_index.keys())

    def list_tags(self) -> List[str]:
        return list(self._tag_index.keys())

    def list_sources(self) -> List[str]:
        return list(self._source_index.keys())

    def count_by_category(self) -> Dict[str, int]:
        return {cat: len(keys) for cat, keys in self._category_index.items()}

    def _update_base_entry(self, semantic_entry: SemanticEntry) -> None:
        key = f"semantic:{semantic_entry.key}"
        base_entry = self._entries.get(key)
        if base_entry:
            base_entry.value = semantic_entry.to_dict()
            base_entry.updated_at = datetime.utcnow()
            base_entry.version += 1

    def _compute_stats(self) -> SemanticStats:
        stats = SemanticStats()
        stats.total_entries = len(self._entries_map)
        stats.entries_by_category = self.count_by_category()
        confidences = [e.confidence for e in self._entries_map.values()]
        if confidences:
            stats.avg_confidence = sum(confidences) / len(confidences)
        stats.total_searches = self._search_count
        if self._search_result_counts:
            stats.avg_search_results = sum(self._search_result_counts) / len(self._search_result_counts)
        stats.embedding_count = sum(
            1 for e in self._entries_map.values() if e.embedding is not None
        )
        dims = [len(e.embedding) for e in self._entries_map.values() if e.embedding]
        if dims:
            stats.avg_embedding_dim = int(sum(dims) / len(dims))
        return stats

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["semantic_entries"] = {
            k: e.to_dict() for k, e in self._entries_map.items()
        }
        base["categories"] = list(self._category_index.keys())
        base["tags"] = list(self._tag_index.keys())
        base["stats"] = self._compute_stats().to_dict()
        return base

    def __repr__(self) -> str:
        stats = self._compute_stats()
        return (
            f"SemanticMemory("
            f"entries={stats.total_entries}, "
            f"categories={len(stats.entries_by_category)}, "
            f"embeddings={stats.embedding_count})"
        )
