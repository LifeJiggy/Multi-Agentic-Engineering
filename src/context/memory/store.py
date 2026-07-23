"""
Memory Store Interface for Multi-Agent Engineering System.

Defines the abstract memory store interface and provides a hybrid memory store
that combines working, episodic, and semantic memory types.
"""

from __future__ import annotations

import logging
import time
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class MemoryType(Enum):
    """Types of memory in the system."""
    WORKING = auto()
    EPISODIC = auto()
    SEMANTIC = auto()
    PROCEDURAL = auto()
    DECLARATIVE = auto()
    EMOTIONAL = auto()


class MemoryPriority(Enum):
    """Priority levels for memory entries."""
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


@dataclass
class MemoryEntry:
    """A single memory entry."""
    content: str
    memory_type: MemoryType
    entry_id: str = ""
    key: str = ""
    embedding: List[float] | None = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    priority: MemoryPriority = MemoryPriority.MEDIUM
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    ttl_seconds: float | None = None
    tags: Set[str] = field(default_factory=set)
    source: str = ""
    confidence: float = 1.0
    decay_rate: float = 0.01
    compressed: bool = False
    parent_id: str = ""
    associations: Set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not self.entry_id:
            self.entry_id = str(uuid.uuid4())

    @property
    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        return (time.time() - self.created_at) > self.ttl_seconds

    @property
    def age_seconds(self) -> float:
        return time.time() - self.created_at

    @property
    def idle_seconds(self) -> float:
        return time.time() - self.last_accessed

    def access(self) -> None:
        self.last_accessed = time.time()
        self.access_count += 1

    def effective_priority(self) -> float:
        base = self.priority.value
        recency_factor = 1.0 / (1.0 + self.idle_seconds / 3600.0)
        access_factor = min(self.access_count, 20) * 0.05
        return base * recency_factor * (1.0 + access_factor) * self.confidence

    def decay(self) -> float:
        age_hours = self.age_seconds / 3600.0
        return self.confidence * (2.71828 ** (-self.decay_rate * age_hours))


@dataclass
class MemoryQuery:
    """Query for searching memory."""
    text: str = ""
    memory_type: MemoryType | None = None
    tags: Set[str] = field(default_factory=set)
    source: str = ""
    min_confidence: float = 0.0
    max_age_seconds: float | None = None
    limit: int = 10
    include_expired: bool = False
    sort_by: str = "relevance"
    metadata_filters: Dict[str, Any] = field(default_factory=dict)
    embedding: List[float] | None = None


@dataclass
class SearchResult:
    """Search result from memory."""
    entry: MemoryEntry
    score: float
    match_type: str = ""
    explanation: str = ""


class MemoryStore(ABC):
    """Abstract interface for memory storage."""

    @abstractmethod
    def store(self, entry: MemoryEntry) -> str:
        """Store a memory entry, return entry_id."""

    @abstractmethod
    def retrieve(self, entry_id: str) -> MemoryEntry | None:
        """Retrieve a memory entry by ID."""

    @abstractmethod
    def update(self, entry: MemoryEntry) -> bool:
        """Update an existing memory entry."""

    @abstractmethod
    def delete(self, entry_id: str) -> bool:
        """Delete a memory entry by ID."""

    @abstractmethod
    def search(self, query: MemoryQuery) -> List[SearchResult]:
        """Search memory entries."""

    @abstractmethod
    def list_all(
        self,
        memory_type: MemoryType | None = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        """List all memory entries with optional type filter."""

    @abstractmethod
    def count(self, memory_type: MemoryType | None = None) -> int:
        """Count memory entries."""

    @abstractmethod
    def clear(self, memory_type: MemoryType | None = None) -> int:
        """Clear memory entries, return count deleted."""

    @abstractmethod
    def get_stats(self) -> Dict[str, Any]:
        """Get memory store statistics."""

    def store_batch(self, entries: List[MemoryEntry]) -> List[str]:
        """Store multiple entries."""
        return [self.store(entry) for entry in entries]

    def delete_batch(self, entry_ids: List[str]) -> int:
        """Delete multiple entries, return count deleted."""
        return sum(1 for eid in entry_ids if self.delete(eid))


class InMemoryMemoryStore(MemoryStore):
    """Simple in-memory memory store implementation."""

    def __init__(self) -> None:
        self._entries: Dict[str, MemoryEntry] = {}
        self._type_index: Dict[MemoryType, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._source_index: Dict[str, Set[str]] = defaultdict(set)
        self._key_index: Dict[str, str] = {}
        self._operation_count = 0

    def store(self, entry: MemoryEntry) -> str:
        self._entries[entry.entry_id] = entry
        self._type_index[entry.memory_type].add(entry.entry_id)
        for tag in entry.tags:
            self._tag_index[tag].add(entry.entry_id)
        if entry.source:
            self._source_index[entry.source].add(entry.entry_id)
        if entry.key:
            self._key_index[entry.key] = entry.entry_id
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
        old_entry = self._entries[entry.entry_id]
        for tag in old_entry.tags:
            self._tag_index[tag].discard(entry.entry_id)
        if old_entry.source:
            self._source_index[old_entry.source].discard(entry.entry_id)
        if old_entry.key:
            self._key_index.pop(old_entry.key, None)

        self._entries[entry.entry_id] = entry
        self._type_index[entry.memory_type].add(entry.entry_id)
        for tag in entry.tags:
            self._tag_index[tag].add(entry.entry_id)
        if entry.source:
            self._source_index[entry.source].add(entry.entry_id)
        if entry.key:
            self._key_index[entry.key] = entry.entry_id
        self._operation_count += 1
        return True

    def delete(self, entry_id: str) -> bool:
        entry = self._entries.pop(entry_id, None)
        if not entry:
            return False
        self._type_index[entry.memory_type].discard(entry_id)
        for tag in entry.tags:
            self._tag_index[tag].discard(entry_id)
        if entry.source:
            self._source_index[entry.source].discard(entry_id)
        if entry.key:
            self._key_index.pop(entry.key, None)
        self._operation_count += 1
        return True

    def search(self, query: MemoryQuery) -> List[SearchResult]:
        candidates: Set[str] | None = None

        if query.memory_type:
            candidates = self._type_index.get(query.memory_type, set()).copy()

        if query.tags:
            tag_results: Set[str] = set()
            for tag in query.tags:
                tag_results |= self._tag_index.get(tag, set())
            if candidates is None:
                candidates = tag_results
            else:
                candidates &= tag_results

        if query.source:
            source_results = self._source_index.get(query.source, set())
            if candidates is None:
                candidates = source_results.copy()
            else:
                candidates &= source_results

        if candidates is None:
            candidates = set(self._entries.keys())

        results: List[SearchResult] = []
        for entry_id in candidates:
            entry = self._entries[entry_id]
            if entry.is_expired and not query.include_expired:
                continue
            if entry.confidence < query.min_confidence:
                continue
            if query.max_age_seconds and entry.age_seconds > query.max_age_seconds:
                continue
            if not self._matches_metadata(entry, query.metadata_filters):
                continue

            score = self._compute_relevance(entry, query)
            results.append(SearchResult(
                entry=entry,
                score=score,
                match_type="keyword" if query.text else "filter",
            ))

        if query.sort_by == "relevance":
            results.sort(key=lambda r: r.score, reverse=True)
        elif query.sort_by == "priority":
            results.sort(key=lambda r: r.entry.effective_priority(), reverse=True)
        elif query.sort_by == "recency":
            results.sort(key=lambda r: r.entry.created_at, reverse=True)
        elif query.sort_by == "access":
            results.sort(key=lambda r: r.entry.access_count, reverse=True)

        return results[: query.limit]

    def _compute_relevance(self, entry: MemoryEntry, query: MemoryQuery) -> float:
        score = 0.0
        if query.text:
            query_words = set(query.text.lower().split())
            entry_words = set(entry.content.lower().split())
            if query_words and entry_words:
                overlap = len(query_words & entry_words)
                score += overlap / len(query_words)
        score += entry.effective_priority() * 0.2
        score += entry.confidence * 0.2
        if query.memory_type and entry.memory_type == query.memory_type:
            score += 0.1
        return score

    def _matches_metadata(
        self, entry: MemoryEntry, filters: Dict[str, Any]
    ) -> bool:
        if not filters:
            return True
        for key, value in filters.items():
            meta_val = entry.metadata.get(key)
            if meta_val is None:
                return False
            if isinstance(value, list):
                if meta_val not in value:
                    return False
            elif meta_val != value:
                return False
        return True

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
        self._type_index.clear()
        self._tag_index.clear()
        self._source_index.clear()
        self._key_index.clear()
        return count

    def get_stats(self) -> Dict[str, Any]:
        type_counts = {mt.name: len(ids) for mt, ids in self._type_index.items() if ids}
        total = len(self._entries)
        expired = sum(1 for e in self._entries.values() if e.is_expired)
        avg_confidence = (
            sum(e.confidence for e in self._entries.values()) / max(total, 1)
        )
        return {
            "total_entries": total,
            "expired_entries": expired,
            "type_distribution": type_counts,
            "tag_count": len(self._tag_index),
            "source_count": len(self._source_index),
            "avg_confidence": round(avg_confidence, 3),
            "operations": self._operation_count,
        }

    def retrieve_by_key(self, key: str) -> MemoryEntry | None:
        entry_id = self._key_index.get(key)
        if entry_id:
            return self.retrieve(entry_id)
        return None

    def retrieve_by_association(self, entry_id: str) -> List[MemoryEntry]:
        entry = self._entries.get(entry_id)
        if not entry:
            return []
        results: List[MemoryEntry] = []
        for assoc_id in entry.associations:
            assoc_entry = self._entries.get(assoc_id)
            if assoc_entry:
                assoc_entry.access()
                results.append(assoc_entry)
        return results


class HybridMemoryStore(MemoryStore):
    """
    Hybrid memory store combining working, episodic, and semantic memory.

    Routes entries to appropriate sub-stores based on memory type and
    provides unified search across all memory types.
    """

    def __init__(self) -> None:
        self._working: InMemoryMemoryStore = InMemoryMemoryStore()
        self._episodic: InMemoryMemoryStore = InMemoryMemoryStore()
        self._semantic: InMemoryMemoryStore = InMemoryMemoryStore()
        self._procedural: InMemoryMemoryStore = InMemoryMemoryStore()
        self._stores: Dict[MemoryType, InMemoryMemoryStore] = {
            MemoryType.WORKING: self._working,
            MemoryType.EPISODIC: self._episodic,
            MemoryType.SEMANTIC: self._semantic,
            MemoryType.PROCEDURAL: self._procedural,
            MemoryType.DECLARATIVE: self._semantic,
            MemoryType.EMOTIONAL: self._episodic,
        }
        self._working_capacity = 1000
        self._consolidation_threshold = 100

    def _get_store(self, memory_type: MemoryType) -> InMemoryMemoryStore:
        return self._stores.get(memory_type, self._semantic)

    def store(self, entry: MemoryEntry) -> str:
        store = self._get_store(entry.memory_type)
        entry_id = store.store(entry)
        if entry.memory_type == MemoryType.WORKING and store.count() > self._working_capacity:
            self._consolidate_working()
        return entry_id

    def retrieve(self, entry_id: str) -> MemoryEntry | None:
        for store in self._stores.values():
            entry = store.retrieve(entry_id)
            if entry:
                return entry
        return None

    def update(self, entry: MemoryEntry) -> bool:
        store = self._get_store(entry.memory_type)
        return store.update(entry)

    def delete(self, entry_id: str) -> bool:
        for store in self._stores.values():
            if store.delete(entry_id):
                return True
        return False

    def search(self, query: MemoryQuery) -> List[SearchResult]:
        all_results: List[SearchResult] = []
        if query.memory_type:
            store = self._get_store(query.memory_type)
            all_results.extend(store.search(query))
        else:
            for store in self._stores.values():
                all_results.extend(store.search(query))

        all_results.sort(key=lambda r: r.score, reverse=True)
        return all_results[: query.limit]

    def list_all(
        self,
        memory_type: MemoryType | None = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        if memory_type:
            store = self._get_store(memory_type)
            return store.list_all(memory_type, limit)
        all_entries: List[MemoryEntry] = []
        for store in self._stores.values():
            all_entries.extend(store.list_all(limit=limit))
        all_entries.sort(key=lambda e: e.effective_priority(), reverse=True)
        return all_entries[:limit]

    def count(self, memory_type: MemoryType | None = None) -> int:
        if memory_type:
            store = self._get_store(memory_type)
            return store.count(memory_type)
        return sum(store.count() for store in self._stores.values())

    def clear(self, memory_type: MemoryType | None = None) -> int:
        if memory_type:
            store = self._get_store(memory_type)
            return store.clear(memory_type)
        total = 0
        for store in self._stores.values():
            total += store.clear()
        return total

    def get_stats(self) -> Dict[str, Any]:
        stats: Dict[str, Any] = {
            "total": self.count(),
            "by_type": {},
        }
        for mt, store in self._stores.items():
            c = store.count()
            if c > 0:
                stats["by_type"][mt.name] = c
        stats["by_type_detail"] = {
            mt.name: store.get_stats()
            for mt, store in self._stores.items()
            if store.count() > 0
        }
        return stats

    def _consolidate_working(self) -> int:
        entries = self._working.list_all(limit=self._working_capacity // 2)
        consolidated = 0
        for entry in entries:
            if entry.effective_priority() < 1.5 and entry.idle_seconds > 600:
                self._episodic.store(entry)
                self._working.delete(entry.entry_id)
                consolidated += 1
        if consolidated > 0:
            logger.info("Consolidated %d entries from working to episodic memory", consolidated)
        return consolidated

    def search_working(self, query: MemoryQuery) -> List[SearchResult]:
        return self._working.search(query)

    def search_episodic(self, query: MemoryQuery) -> List[SearchResult]:
        return self._episodic.search(query)

    def search_semantic(self, query: MemoryQuery) -> List[SearchResult]:
        return self._semantic.search(query)

    def get_by_key(self, key: str) -> MemoryEntry | None:
        for store in self._stores.values():
            entry = store.retrieve_by_key(key)
            if entry:
                return entry
        return None

    def get_associations(self, entry_id: str) -> List[MemoryEntry]:
        entry = self.retrieve(entry_id)
        if not entry:
            return []
        results: List[MemoryEntry] = []
        for assoc_id in entry.associations:
            assoc = self.retrieve(assoc_id)
            if assoc:
                results.append(assoc)
        return results

    def prune_expired(self) -> int:
        pruned = 0
        for store in self._stores.values():
            entries = store.list_all(limit=10000)
            for entry in entries:
                if entry.is_expired:
                    store.delete(entry.entry_id)
                    pruned += 1
        return pruned

    def get_working_entries(self) -> List[MemoryEntry]:
        return self._working.list_all()

    def get_episodic_entries(self) -> List[MemoryEntry]:
        return self._episodic.list_all()

    def get_semantic_entries(self) -> List[MemoryEntry]:
        return self._semantic.list_all()
