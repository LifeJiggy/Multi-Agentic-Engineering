"""Base memory interface and core memory abstractions.

Defines the foundational Memory protocol and abstract base classes that all
memory implementations (working, episodic, semantic, procedural) must follow.
Includes memory entries, search results, memory configuration, and lifecycle hooks.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, Generic, List, Optional, Protocol, Set, TypeVar, runtime_checkable

logger = logging.getLogger(__name__)

T = TypeVar("T")


class MemoryType(Enum):
    WORKING = "working"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"


class MemoryPriority(Enum):
    LOW = 1
    NORMAL = 5
    HIGH = 8
    CRITICAL = 10


class MemoryEvictionStrategy(Enum):
    LRU = "lru"
    LFU = "lfu"
    TTL = "ttl"
    PRIORITY = "priority"
    COMPOSITE = "composite"


@dataclass
class MemoryEntry:
    key: str
    value: Any
    memory_type: MemoryType
    priority: MemoryPriority = MemoryPriority.NORMAL
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    accessed_at: Optional[datetime] = None
    access_count: int = 0
    ttl_seconds: Optional[float] = None
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None
    source: str = ""
    version: int = 1
    checksum: Optional[str] = None

    def __post_init__(self) -> None:
        if self.checksum is None:
            self.checksum = self._compute_checksum()

    def _compute_checksum(self) -> str:
        content = f"{self.key}:{str(self.value)}:{self.memory_type.value}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        elapsed = (datetime.utcnow() - self.created_at).total_seconds()
        return elapsed > self.ttl_seconds

    def touch(self) -> None:
        self.accessed_at = datetime.utcnow()
        self.access_count += 1

    def age_seconds(self) -> float:
        return (datetime.utcnow() - self.created_at).total_seconds()

    def staleness_seconds(self) -> float:
        if self.accessed_at is None:
            return self.age_seconds()
        return (datetime.utcnow() - self.accessed_at).total_seconds()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "memory_type": self.memory_type.value,
            "priority": self.priority.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "accessed_at": self.accessed_at.isoformat() if self.accessed_at else None,
            "access_count": self.access_count,
            "ttl_seconds": self.ttl_seconds,
            "tags": list(self.tags),
            "metadata": self.metadata,
            "source": self.source,
            "version": self.version,
            "checksum": self.checksum,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MemoryEntry:
        return cls(
            key=data["key"],
            value=data["value"],
            memory_type=MemoryType(data["memory_type"]),
            priority=MemoryPriority(data.get("priority", 5)),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            accessed_at=(
                datetime.fromisoformat(data["accessed_at"])
                if data.get("accessed_at")
                else None
            ),
            access_count=data.get("access_count", 0),
            ttl_seconds=data.get("ttl_seconds"),
            tags=set(data.get("tags", [])),
            metadata=data.get("metadata", {}),
            source=data.get("source", ""),
            version=data.get("version", 1),
            checksum=data.get("checksum"),
        )


@dataclass
class MemorySearchResult:
    entry: MemoryEntry
    score: float
    distance: Optional[float] = None
    explanation: str = ""

    @property
    def key(self) -> str:
        return self.entry.key

    @property
    def value(self) -> Any:
        return self.entry.value


@dataclass
class MemoryStats:
    total_entries: int = 0
    entries_by_type: Dict[str, int] = field(default_factory=dict)
    total_size_bytes: int = 0
    avg_access_count: float = 0.0
    oldest_entry_age_seconds: float = 0.0
    newest_entry_age_seconds: float = 0.0
    eviction_count: int = 0
    hit_count: int = 0
    miss_count: int = 0
    hit_rate: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_entries": self.total_entries,
            "entries_by_type": self.entries_by_type,
            "total_size_bytes": self.total_size_bytes,
            "avg_access_count": self.avg_access_count,
            "oldest_entry_age_seconds": self.oldest_entry_age_seconds,
            "newest_entry_age_seconds": self.newest_entry_age_seconds,
            "eviction_count": self.eviction_count,
            "hit_count": self.hit_count,
            "miss_count": self.miss_count,
            "hit_rate": self.hit_rate,
        }


@dataclass
class MemoryConfig:
    memory_type: MemoryType
    max_entries: int = 1000
    max_size_bytes: int = 10 * 1024 * 1024  # 10MB
    default_ttl_seconds: Optional[float] = None
    eviction_strategy: MemoryEvictionStrategy = MemoryEvictionStrategy.LRU
    eviction_threshold: float = 0.8
    enable_embeddings: bool = False
    embedding_dimensions: int = 1536
    consolidation_interval_seconds: float = 300.0
    auto_consolidate: bool = True
    track_access_patterns: bool = True
    enable_versioning: bool = True
    max_versions: int = 10

    def to_dict(self) -> Dict[str, Any]:
        return {
            "memory_type": self.memory_type.value,
            "max_entries": self.max_entries,
            "max_size_bytes": self.max_size_bytes,
            "default_ttl_seconds": self.default_ttl_seconds,
            "eviction_strategy": self.eviction_strategy.value,
            "eviction_threshold": self.eviction_threshold,
            "enable_embeddings": self.enable_embeddings,
            "embedding_dimensions": self.embedding_dimensions,
            "consolidation_interval_seconds": self.consolidation_interval_seconds,
            "auto_consolidate": self.auto_consolidate,
            "track_access_patterns": self.track_access_patterns,
            "enable_versioning": self.enable_versioning,
            "max_versions": self.max_versions,
        }


@runtime_checkable
class MemoryObserver(Protocol):
    def on_store(self, entry: MemoryEntry) -> None: ...
    def on_retrieve(self, entry: MemoryEntry) -> None: ...
    def on_evict(self, entry: MemoryEntry) -> None: ...
    def on_consolidate(self, entries: List[MemoryEntry]) -> None: ...


class BaseMemory(ABC):
    def __init__(self, config: MemoryConfig) -> None:
        self._config = config
        self._entries: Dict[str, MemoryEntry] = {}
        self._access_order: List[str] = []
        self._access_frequency: Dict[str, int] = {}
        self._observers: List[MemoryObserver] = []
        self._stats = MemoryStats()
        self._consolidation_timer: Optional[float] = None
        self._lock_enabled = True

    @property
    def config(self) -> MemoryConfig:
        return self._config

    @property
    def stats(self) -> MemoryStats:
        return self._compute_stats()

    def add_observer(self, observer: MemoryObserver) -> None:
        self._observers.append(observer)

    def remove_observer(self, observer: MemoryObserver) -> None:
        self._observers = [o for o in self._observers if o is not observer]

    def store(
        self,
        key: str,
        value: Any,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "",
    ) -> MemoryEntry:
        now = datetime.utcnow()
        existing = self._entries.get(key)
        if existing:
            existing.value = value
            existing.updated_at = now
            existing.priority = priority
            if ttl_seconds is not None:
                existing.ttl_seconds = ttl_seconds
            if tags:
                existing.tags.update(tags)
            if metadata:
                existing.metadata.update(metadata)
            existing.version += 1
            existing.checksum = existing._compute_checksum()
            entry = existing
        else:
            entry = MemoryEntry(
                key=key,
                value=value,
                memory_type=self._config.memory_type,
                priority=priority,
                ttl_seconds=ttl_seconds or self._config.default_ttl_seconds,
                tags=tags or set(),
                metadata=metadata or {},
                source=source,
            )
            self._entries[key] = entry
        self._access_order.append(key)
        self._access_frequency[key] = self._access_frequency.get(key, 0) + 1
        self._notify_store(entry)
        if self._should_evict():
            self._evict()
        return entry

    def retrieve(self, key: str) -> Optional[Any]:
        entry = self._entries.get(key)
        if entry is None:
            self._stats.miss_count += 1
            return None
        if entry.is_expired():
            self._evict_entry(key)
            self._stats.miss_count += 1
            return None
        entry.touch()
        self._access_order.append(key)
        self._access_frequency[key] = self._access_frequency.get(key, 0) + 1
        self._notify_retrieve(entry)
        self._stats.hit_count += 1
        return entry.value

    def get_entry(self, key: str) -> Optional[MemoryEntry]:
        entry = self._entries.get(key)
        if entry and not entry.is_expired():
            return entry
        return None

    def exists(self, key: str) -> bool:
        entry = self._entries.get(key)
        if entry is None:
            return False
        if entry.is_expired():
            self._evict_entry(key)
            return False
        return True

    def delete(self, key: str) -> bool:
        entry = self._entries.pop(key, None)
        if entry:
            self._access_order = [k for k in self._access_order if k != key]
            self._access_frequency.pop(key, None)
            self._notify_evict(entry)
            return True
        return False

    def clear(self) -> int:
        count = len(self._entries)
        for entry in list(self._entries.values()):
            self._notify_evict(entry)
        self._entries.clear()
        self._access_order.clear()
        self._access_frequency.clear()
        return count

    def keys(self) -> List[str]:
        return [k for k in self._entries if not self._entries[k].is_expired()]

    def values(self) -> List[Any]:
        return [
            e.value for e in self._entries.values() if not e.is_expired()
        ]

    def items(self) -> List[MemoryEntry]:
        return [e for e in self._entries.values() if not e.is_expired()]

    def size_bytes(self) -> int:
        import sys
        total = 0
        for entry in self._entries.values():
            total += sys.getsizeof(str(entry.value))
            total += sys.getsizeof(entry.key)
            total += 200  # overhead for entry object
        return total

    @abstractmethod
    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
    ) -> List[MemorySearchResult]:
        pass

    def consolidate(self) -> List[MemoryEntry]:
        expired_keys = [k for k, e in self._entries.items() if e.is_expired()]
        for key in expired_keys:
            self._evict_entry(key)
        duplicates = self._find_duplicates()
        merged = []
        for group in duplicates:
            best = max(group, key=lambda e: e.priority.value)
            for entry in group:
                if entry is not best:
                    self._merge_entry(best, entry)
                    self._evict_entry(entry.key)
            merged.append(best)
        if merged:
            self._notify_consolidate(merged)
        return merged

    def _find_duplicates(self) -> List[List[MemoryEntry]]:
        seen_checksums: Dict[str, List[MemoryEntry]] = {}
        for entry in self._entries.values():
            if entry.checksum:
                seen_checksums.setdefault(entry.checksum, []).append(entry)
        return [group for group in seen_checksums.values() if len(group) > 1]

    def _merge_entry(self, target: MemoryEntry, source: MemoryEntry) -> None:
        if source.priority.value > target.priority.value:
            target.priority = source.priority
        if source.access_count > target.access_count:
            target.access_count = source.access_count
            target.accessed_at = source.accessed_at
        target.tags.update(source.tags)
        target.metadata.update(source.metadata)
        target.updated_at = datetime.utcnow()
        target.version += 1
        target.checksum = target._compute_checksum()

    def _should_evict(self) -> bool:
        if len(self._entries) > self._config.max_entries:
            return True
        if self.size_bytes() > self._config.max_size_bytes * self._config.eviction_threshold:
            return True
        return False

    def _evict(self) -> None:
        strategy = self._config.eviction_strategy
        if strategy == MemoryEvictionStrategy.LRU:
            self._evict_lru()
        elif strategy == MemoryEvictionStrategy.LFU:
            self._evict_lfu()
        elif strategy == MemoryEvictionStrategy.TTL:
            self._evict_expired()
        elif strategy == MemoryEvictionStrategy.PRIORITY:
            self._evict_lowest_priority()
        elif strategy == MemoryEvictionStrategy.COMPOSITE:
            self._evict_composite()
        self._stats.eviction_count += 1

    def _evict_lru(self) -> None:
        if not self._access_order:
            return
        oldest_key = self._access_order.pop(0)
        self._evict_entry(oldest_key)

    def _evict_lfu(self) -> None:
        if not self._access_frequency:
            return
        least_freq_key = min(self._access_frequency, key=self._access_frequency.get)
        self._evict_entry(least_freq_key)

    def _evict_expired(self) -> None:
        expired = [k for k, e in self._entries.items() if e.is_expired()]
        for key in expired:
            self._evict_entry(key)

    def _evict_lowest_priority(self) -> None:
        if not self._entries:
            return
        lowest_key = min(
            self._entries.keys(),
            key=lambda k: self._entries[k].priority.value,
        )
        self._evict_entry(lowest_key)

    def _evict_composite(self) -> None:
        if not self._entries:
            return
        now = datetime.utcnow()
        def composite_score(entry: MemoryEntry) -> float:
            age = (now - entry.created_at).total_seconds()
            staleness = (now - (entry.accessed_at or entry.created_at)).total_seconds()
            return (
                entry.priority.value * 0.3
                + min(entry.access_count, 100) * 0.003
                - age * 0.0001
                - staleness * 0.0002
            )
        worst_key = min(self._entries.keys(), key=lambda k: composite_score(self._entries[k]))
        self._evict_entry(worst_key)

    def _evict_entry(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry:
            self._access_order = [k for k in self._access_order if k != key]
            self._access_frequency.pop(key, None)
            self._notify_evict(entry)

    def _notify_store(self, entry: MemoryEntry) -> None:
        for observer in self._observers:
            try:
                observer.on_store(entry)
            except Exception as e:
                logger.warning("Memory observer on_store error: %s", e)

    def _notify_retrieve(self, entry: MemoryEntry) -> None:
        for observer in self._observers:
            try:
                observer.on_retrieve(entry)
            except Exception as e:
                logger.warning("Memory observer on_retrieve error: %s", e)

    def _notify_evict(self, entry: MemoryEntry) -> None:
        for observer in self._observers:
            try:
                observer.on_evict(entry)
            except Exception as e:
                logger.warning("Memory observer on_evict error: %s", e)

    def _notify_consolidate(self, entries: List[MemoryEntry]) -> None:
        for observer in self._observers:
            try:
                observer.on_consolidate(entries)
            except Exception as e:
                logger.warning("Memory observer on_consolidate error: %s", e)

    def _compute_stats(self) -> MemoryStats:
        stats = MemoryStats()
        valid_entries = [e for e in self._entries.values() if not e.is_expired()]
        stats.total_entries = len(valid_entries)
        for entry in valid_entries:
            mt = entry.memory_type.value
            stats.entries_by_type[mt] = stats.entries_by_type.get(mt, 0) + 1
        stats.total_size_bytes = self.size_bytes()
        if valid_entries:
            stats.avg_access_count = (
                sum(e.access_count for e in valid_entries) / len(valid_entries)
            )
            ages = [e.age_seconds() for e in valid_entries]
            stats.oldest_entry_age_seconds = max(ages)
            stats.newest_entry_age_seconds = min(ages)
        total = stats.hit_count + stats.miss_count
        stats.hit_rate = stats.hit_count / total if total > 0 else 0.0
        return stats

    def to_dict(self) -> Dict[str, Any]:
        return {
            "config": self._config.to_dict(),
            "entries": {k: e.to_dict() for k, e in self._entries.items()},
            "stats": self._compute_stats().to_dict(),
        }

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: str) -> bool:
        return self.exists(key)

    def __getitem__(self, key: str) -> Any:
        value = self.retrieve(key)
        if value is None:
            raise KeyError(key)
        return value

    def __setitem__(self, key: str, value: Any) -> None:
        self.store(key, value)

    def __delitem__(self, key: str) -> None:
        if not self.delete(key):
            raise KeyError(key)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"type={self._config.memory_type.value}, "
            f"entries={len(self._entries)})"
        )
