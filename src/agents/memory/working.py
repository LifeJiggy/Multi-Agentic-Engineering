"""Working memory implementation for the Multi-Agent Engineering System.

Provides short-term, high-bandwidth memory for active reasoning tasks.
Working memory stores the current context, recent interactions, and
scratch-pad state that agents need during execution.
"""

from __future__ import annotations

import json
import logging
import time
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class MemoryPriority(Enum):
    """Priority levels for working memory entries."""

    LOW = auto()
    NORMAL = auto()
    HIGH = auto()
    CRITICAL = auto()


@dataclass
class MemoryEntry:
    """A single entry in working memory."""

    key: str
    value: Any
    priority: MemoryPriority = MemoryPriority.NORMAL
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    ttl_seconds: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)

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

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "priority": self.priority.name,
            "created_at": self.created_at,
            "access_count": self.access_count,
            "age_seconds": round(self.age_seconds, 3),
            "tags": list(self.tags),
        }


@dataclass
class ScratchPad:
    """Temporary scratch pad for intermediate calculations."""

    entries: Dict[str, Any] = field(default_factory=dict)
    history: List[Tuple[str, Any, float]] = field(default_factory=list)

    def set(self, key: str, value: Any) -> None:
        self.entries[key] = value
        self.history.append((key, value, time.time()))

    def get(self, key: str, default: Any = None) -> Any:
        return self.entries.get(key, default)

    def delete(self, key: str) -> bool:
        if key in self.entries:
            del self.entries[key]
            return True
        return False

    def clear(self) -> None:
        self.entries.clear()
        self.history.clear()

    def recent(self, n: int = 10) -> List[Tuple[str, Any, float]]:
        return self.history[-n:]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry_count": len(self.entries),
            "history_length": len(self.history),
            "keys": list(self.entries.keys()),
        }


@dataclass
class ContextWindow:
    """Sliding context window for conversation history."""

    messages: List[Dict[str, str]] = field(default_factory=list)
    max_messages: int = 50
    max_tokens_estimate: int = 100000

    @property
    def token_estimate(self) -> int:
        return sum(len(m.get("content", "")) // 4 for m in self.messages)

    @property
    def message_count(self) -> int:
        return len(self.messages)

    def add(self, role: str, content: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        entry = {
            "role": role,
            "content": content,
            "timestamp": time.time(),
        }
        if metadata:
            entry["metadata"] = metadata
        self.messages.append(entry)
        self._trim()

    def _trim(self) -> None:
        while len(self.messages) > self.max_messages:
            self.messages.pop(0)
        while self.token_estimate > self.max_tokens_estimate and len(self.messages) > 1:
            self.messages.pop(0)

    def get_recent(self, n: int = 10) -> List[Dict[str, str]]:
        return self.messages[-n:]

    def search(self, query: str) -> List[Dict[str, str]]:
        query_lower = query.lower()
        return [
            m for m in self.messages
            if query_lower in m.get("content", "").lower()
        ]

    def clear(self) -> None:
        self.messages.clear()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_count": self.message_count,
            "token_estimate": self.token_estimate,
            "max_messages": self.max_messages,
        }


@dataclass
class StateSnapshot:
    """Snapshot of working memory state at a point in time."""

    snapshot_id: str
    timestamp: float
    context_entries: Dict[str, Any]
    scratch_entries: Dict[str, Any]
    context_window_state: List[Dict[str, str]]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "timestamp": self.timestamp,
            "context_count": len(self.context_entries),
            "scratch_count": len(self.scratch_entries),
            "window_size": len(self.context_window_state),
        }

    def save(self, path: str) -> None:
        import pathlib
        p = pathlib.Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2, default=str), encoding="utf-8")


class WorkingMemory:
    """Short-term working memory for active reasoning.

    Manages context, scratch-pad calculations, and conversation history
    with priority-based eviction and TTL support.
    """

    def __init__(
        self,
        max_entries: int = 1000,
        max_context_tokens: int = 100000,
        max_messages: int = 50,
        agent_id: str = "",
    ) -> None:
        self._agent_id = agent_id
        self._entries: OrderedDict[str, MemoryEntry] = OrderedDict()
        self._max_entries = max_entries
        self._scratch = ScratchPad()
        self._context = ContextWindow(max_messages=max_messages, max_tokens_estimate=max_context_tokens)
        self._snapshots: List[StateSnapshot] = []
        self._lock = threading.RLock()
        self._access_log: List[Tuple[str, float]] = []
        self._eviction_count = 0

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    @property
    def scratch(self) -> ScratchPad:
        return self._scratch

    @property
    def context(self) -> ContextWindow:
        return self._context

    def store(
        self,
        key: str,
        value: Any,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            if key in self._entries:
                entry = self._entries[key]
                entry.value = value
                entry.priority = priority
                entry.access()
                if tags:
                    entry.tags.update(tags)
                if metadata:
                    entry.metadata.update(metadata)
                return

            if len(self._entries) >= self._max_entries:
                self._evict()

            entry = MemoryEntry(
                key=key,
                value=value,
                priority=priority,
                ttl_seconds=ttl_seconds,
                tags=tags or set(),
                metadata=metadata or {},
            )
            self._entries[key] = entry
            logger.debug("Stored key=%s priority=%s", key, priority.name)

    def retrieve(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.is_expired:
                del self._entries[key]
                return None
            entry.access()
            self._access_log.append((key, time.time()))
            return entry.value

    def contains(self, key: str) -> bool:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            return not entry.is_expired

    def remove(self, key: str) -> bool:
        with self._lock:
            if key in self._entries:
                del self._entries[key]
                return True
            return False

    def search(self, query: str) -> List[Tuple[str, Any]]:
        results = []
        query_lower = query.lower()
        with self._lock:
            for key, entry in self._entries.items():
                if entry.is_expired:
                    continue
                if query_lower in key.lower():
                    results.append((key, entry.value))
                    continue
                if isinstance(entry.value, str) and query_lower in entry.value.lower():
                    results.append((key, entry.value))
        return results

    def get_by_tag(self, tag: str) -> List[Tuple[str, Any]]:
        results = []
        with self._lock:
            for key, entry in self._entries.items():
                if not entry.is_expired and tag in entry.tags:
                    results.append((key, entry.value))
        return results

    def get_by_priority(self, priority: MemoryPriority) -> List[Tuple[str, Any]]:
        results = []
        with self._lock:
            for key, entry in self._entries.items():
                if not entry.is_expired and entry.priority == priority:
                    results.append((key, entry.value))
        return results

    def _evict(self) -> None:
        expired = [k for k, e in self._entries.items() if e.is_expired]
        for k in expired:
            del self._entries[k]
            self._eviction_count += 1

        if len(self._entries) >= self._max_entries:
            priorities = [
                (MemoryPriority.LOW, 1.0),
                (MemoryPriority.NORMAL, 0.5),
                (MemoryPriority.HIGH, 0.1),
                (MemoryPriority.CRITICAL, 0.0),
            ]
            for priority, fraction in priorities:
                candidates = [
                    k for k, e in self._entries.items()
                    if e.priority == priority
                ]
                to_remove = max(1, int(len(candidates) * fraction))
                for k in candidates[:to_remove]:
                    del self._entries[k]
                    self._eviction_count += 1
                if len(self._entries) < self._max_entries:
                    break

    def add_context(self, role: str, content: str, **metadata: Any) -> None:
        self._context.add(role, content, metadata if metadata else None)

    def get_context(self, n: int = 10) -> List[Dict[str, str]]:
        return self._context.get_recent(n)

    def search_context(self, query: str) -> List[Dict[str, str]]:
        return self._context.search(query)

    def snapshot(self) -> StateSnapshot:
        with self._lock:
            snap = StateSnapshot(
                snapshot_id=str(uuid.uuid4())[:8],
                timestamp=time.time(),
                context_entries={k: v.value for k, v in self._entries.items()},
                scratch_entries=dict(self._scratch.entries),
                context_window_state=list(self._context.messages),
            )
            self._snapshots.append(snap)
            return snap

    def restore(self, snapshot: StateSnapshot) -> None:
        with self._lock:
            self._entries.clear()
            for key, value in snapshot.context_entries.items():
                self._entries[key] = MemoryEntry(key=key, value=value)
            self._scratch.entries = dict(snapshot.scratch_entries)
            self._context.messages = list(snapshot.context_window_state)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._scratch.clear()
            self._context.clear()

    def clear_expired(self) -> int:
        with self._lock:
            expired = [k for k, e in self._entries.items() if e.is_expired]
            for k in expired:
                del self._entries[k]
            return len(expired)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            priority_counts: Dict[str, int] = {}
            for entry in self._entries.values():
                pname = entry.priority.name
                priority_counts[pname] = priority_counts.get(pname, 0) + 1
            return {
                "agent_id": self._agent_id,
                "entry_count": len(self._entries),
                "max_entries": self._max_entries,
                "utilization": round(len(self._entries) / max(1, self._max_entries), 3),
                "priority_counts": priority_counts,
                "scratch": self._scratch.to_dict(),
                "context": self._context.to_dict(),
                "eviction_count": self._eviction_count,
                "snapshot_count": len(self._snapshots),
            }

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: str) -> bool:
        return self.contains(key)

    def __getitem__(self, key: str) -> Any:
        value = self.retrieve(key)
        if value is None:
            raise KeyError(key)
        return value

    def __setitem__(self, key: str, value: Any) -> None:
        self.store(key, value)

    def __delitem__(self, key: str) -> None:
        if not self.remove(key):
            raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(list(self._entries.keys()))

    def get_all_keys(self) -> List[str]:
        """Return all keys currently in working memory."""
        with self._lock:
            return list(self._entries.keys())

    def get_all_entries(self) -> Dict[str, Any]:
        """Return all key-value pairs as a dictionary."""
        with self._lock:
            return {k: v.value for k, v in self._entries.items() if not v.is_expired}

    def peek(self, key: str) -> Optional[Any]:
        """Retrieve without updating access time."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry.is_expired:
                return None
            return entry.value

    def get_entry_info(self, key: str) -> Optional[Dict[str, Any]]:
        """Get metadata about a specific entry."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            return entry.to_dict()

    def bulk_store(self, items: Dict[str, Any], priority: MemoryPriority = MemoryPriority.NORMAL) -> int:
        """Store multiple items at once. Returns count stored."""
        count = 0
        for key, value in items.items():
            self.store(key, value, priority=priority)
            count += 1
        return count

    def bulk_retrieve(self, keys: List[str]) -> Dict[str, Any]:
        """Retrieve multiple items at once."""
        results = {}
        for key in keys:
            value = self.retrieve(key)
            if value is not None:
                results[key] = value
        return results

    def bulk_remove(self, keys: List[str]) -> int:
        """Remove multiple items at once. Returns count removed."""
        count = 0
        for key in keys:
            if self.remove(key):
                count += 1
        return count

    def get_most_accessed(self, n: int = 10) -> List[Tuple[str, Any, int]]:
        """Return the n most accessed entries as (key, value, access_count)."""
        with self._lock:
            sorted_entries = sorted(
                self._entries.values(),
                key=lambda e: e.access_count,
                reverse=True,
            )
        return [(e.key, e.value, e.access_count) for e in sorted_entries[:n] if not e.is_expired]

    def get_most_recent(self, n: int = 10) -> List[Tuple[str, Any, float]]:
        """Return the n most recently accessed entries."""
        with self._lock:
            sorted_entries = sorted(
                self._entries.values(),
                key=lambda e: e.last_accessed,
                reverse=True,
            )
        return [(e.key, e.value, e.last_accessed) for e in sorted_entries[:n] if not e.is_expired]

    def get_oldest(self, n: int = 10) -> List[Tuple[str, Any, float]]:
        """Return the n oldest entries by creation time."""
        with self._lock:
            sorted_entries = sorted(
                self._entries.values(),
                key=lambda e: e.created_at,
            )
        return [(e.key, e.value, e.age_seconds) for e in sorted_entries[:n] if not e.is_expired]

    def update_ttl(self, key: str, ttl_seconds: float) -> bool:
        """Update the TTL for an existing entry."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            entry.ttl_seconds = ttl_seconds
            entry.created_at = time.time()
            return True

    def get_entries_by_tag(self, tag: str) -> List[Tuple[str, Any]]:
        """Get all entries with a specific tag."""
        results = []
        with self._lock:
            for key, entry in self._entries.items():
                if not entry.is_expired and tag in entry.tags:
                    results.append((key, entry.value))
        return results

    def update_entry_tags(self, key: str, tags: Set[str], merge: bool = True) -> bool:
        """Update tags on an existing entry."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            if merge:
                entry.tags.update(tags)
            else:
                entry.tags = tags
            return True

    def add_to_scratch(self, key: str, value: Any) -> None:
        """Add an entry to the scratch pad."""
        self._scratch.set(key, value)

    def get_from_scratch(self, key: str, default: Any = None) -> Any:
        """Get an entry from the scratch pad."""
        return self._scratch.get(key, default)

    def clear_scratch(self) -> None:
        """Clear the scratch pad."""
        self._scratch.clear()

    def add_message(self, role: str, content: str, **metadata: Any) -> None:
        """Add a message to the context window."""
        self._context.add(role, content, metadata if metadata else None)

    def get_messages(self, n: int = 10) -> List[Dict[str, str]]:
        """Get the n most recent messages."""
        return self._context.get_recent(n)

    def search_messages(self, query: str) -> List[Dict[str, str]]:
        """Search messages by content."""
        return self._context.search(query)

    def clear_messages(self) -> None:
        """Clear the message context window."""
        self._context.clear()

    def create_snapshot(self) -> StateSnapshot:
        """Create and store a state snapshot."""
        return self.snapshot()

    def restore_snapshot(self, snapshot_id: str) -> bool:
        """Restore from a stored snapshot by ID."""
        for snap in self._snapshots:
            if snap.snapshot_id == snapshot_id:
                self.restore(snap)
                return True
        return False

    def list_snapshots(self) -> List[Dict[str, Any]]:
        """List all stored snapshots."""
        return [s.to_dict() for s in self._snapshots]

    def clear_snapshots(self) -> int:
        """Clear all stored snapshots. Returns count cleared."""
        count = len(self._snapshots)
        self._snapshots.clear()
        return count

    def export_state(self) -> Dict[str, Any]:
        """Export the full working memory state."""
        with self._lock:
            return {
                "entries": {k: v.value for k, v in self._entries.items()},
                "scratch": dict(self._scratch.entries),
                "context": list(self._context.messages),
                "stats": self.stats(),
            }

    def import_state(self, state: Dict[str, Any]) -> None:
        """Import a previously exported state."""
        with self._lock:
            self._entries.clear()
            for key, value in state.get("entries", {}).items():
                self._entries[key] = MemoryEntry(key=key, value=value)
            self._scratch.entries = dict(state.get("scratch", {}))
            self._context.messages = list(state.get("context", []))

    def __repr__(self) -> str:
        return (
            f"WorkingMemory(agent={self._agent_id!r}, "
            f"entries={len(self._entries)}/{self._max_entries})"
        )
