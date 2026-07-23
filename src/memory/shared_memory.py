"""Shared memory for concurrent multi-agent access.

Provides SharedMemory, a thread-safe memory backend that enables multiple
agents to read and write shared state concurrently. Implements read/write locks,
memory namespaces for isolation, memory sharing protocols, and conflict resolution
strategies.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryPriority,
    MemorySearchResult,
    MemoryStats,
    MemoryType,
)

logger = logging.getLogger(__name__)


class ConflictStrategy(Enum):
    LAST_WRITE = "last_write"
    FIRST_WRITE = "first_write"
    MERGE = "merge"
    VERSION_VECTOR = "version_vector"
    AGENT_PRIORITY = "agent_priority"


class LockMode(Enum):
    READ = "read"
    WRITE = "write"


class ShareScope(Enum):
    PRIVATE = "private"
    NAMESPACE = "namespace"
    GLOBAL = "global"


@dataclass
class SharedMemoryConfig:
    max_agents: int = 50
    default_namespace: str = "default"
    conflict_strategy: ConflictStrategy = ConflictStrategy.LAST_WRITE
    read_lock_timeout: float = 5.0
    write_lock_timeout: float = 10.0
    enable_version_vectors: bool = True
    enable_change_log: bool = True
    max_change_log_size: int = 10000
    enable_agent_isolation: bool = True
    heartbeat_interval: float = 30.0
    stale_agent_threshold: float = 120.0


@dataclass
class AgentInfo:
    agent_id: str
    name: str
    connected_at: datetime = field(default_factory=datetime.utcnow)
    last_heartbeat: datetime = field(default_factory=datetime.utcnow)
    active_locks: int = 0
    operations_count: int = 0
    namespaces: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_stale(self) -> bool:
        elapsed = (datetime.utcnow() - self.last_heartbeat).total_seconds()
        return elapsed > 120.0

    def heartbeat(self) -> None:
        self.last_heartbeat = datetime.utcnow()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "connected_at": self.connected_at.isoformat(),
            "last_heartbeat": self.last_heartbeat.isoformat(),
            "active_locks": self.active_locks,
            "operations_count": self.operations_count,
            "is_stale": self.is_stale,
            "namespaces": list(self.namespaces),
        }


@dataclass
class ChangeEntry:
    change_id: str
    agent_id: str
    namespace: str
    key: str
    operation: str
    timestamp: datetime
    old_value: Optional[Any] = None
    new_value: Optional[Any] = None
    version: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "change_id": self.change_id,
            "agent_id": self.agent_id,
            "namespace": self.namespace,
            "key": self.key,
            "operation": self.operation,
            "timestamp": self.timestamp.isoformat(),
            "version": self.version,
        }


@dataclass
class VersionVector:
    versions: Dict[str, int] = field(default_factory=dict)

    def increment(self, agent_id: str) -> None:
        self.versions[agent_id] = self.versions.get(agent_id, 0) + 1

    def merge(self, other: "VersionVector") -> None:
        for agent_id, version in other.versions.items():
            self.versions[agent_id] = max(self.versions.get(agent_id, 0), version)

    def is_newer_than(self, other: "VersionVector") -> bool:
        for agent_id, version in self.versions.items():
            if version > other.versions.get(agent_id, 0):
                return True
        return False

    def to_dict(self) -> Dict[str, int]:
        return dict(self.versions)


@dataclass
class SharedEntry:
    key: str
    value: Any
    namespace: str
    owner_agent: str
    version_vector: VersionVector
    scope: ShareScope = ShareScope.GLOBAL
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    access_count: int = 0
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    ttl_seconds: Optional[float] = None

    @property
    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        elapsed = (datetime.utcnow() - self.created_at).total_seconds()
        return elapsed > self.ttl_seconds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "namespace": self.namespace,
            "owner_agent": self.owner_agent,
            "scope": self.scope.value,
            "version_vector": self.version_vector.to_dict(),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "access_count": self.access_count,
            "tags": list(self.tags),
        }


class ReadWriteLock:
    """Multiple-reader, single-writer lock."""

    def __init__(self) -> None:
        self._read_ready = threading.Condition(threading.Lock())
        self._readers: int = 0
        self._writer: Optional[str] = None

    def acquire_read(self, timeout: float = 5.0) -> bool:
        if not self._read_ready.acquire(timeout=timeout):
            return False
        try:
            while self._writer is not None:
                if not self._read_ready.wait(timeout=timeout):
                    return False
            self._readers += 1
        finally:
            self._read_ready.release()
        return True

    def release_read(self) -> None:
        with self._read_ready:
            self._readers -= 1
            if self._readers == 0:
                self._read_ready.notify_all()

    def acquire_write(self, agent_id: str, timeout: float = 10.0) -> bool:
        if not self._read_ready.acquire(timeout=timeout):
            return False
        try:
            while self._writer is not None or self._readers > 0:
                if not self._read_ready.wait(timeout=timeout):
                    return False
            self._writer = agent_id
        finally:
            self._read_ready.release()
        return True

    def release_write(self) -> None:
        with self._read_ready:
            self._writer = None
            self._read_ready.notify_all()

    @property
    def is_locked(self) -> bool:
        return self._writer is not None or self._readers > 0


class SharedMemory(BaseMemory):
    """Thread-safe shared memory for multi-agent systems.

    Enables concurrent read/write access across multiple agents with namespace
    isolation, version-vector conflict resolution, change logging, and agent
    lifecycle management.

    Usage::

        sm = SharedMemory()
        agent_a = sm.register_agent("agent_a", "Research Agent")
        agent_b = sm.register_agent("agent_b", "Coding Agent")

        sm.store("shared_state", {"step": 1}, agent_id=agent_a,
                 namespace="project_x", scope=ShareScope.GLOBAL)

        state = sm.retrieve("shared_state", agent_id=agent_b, namespace="project_x")
    """

    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        shared_config: Optional[SharedMemoryConfig] = None,
    ) -> None:
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.WORKING,
                max_entries=50000,
                max_size_bytes=200 * 1024 * 1024,
                eviction_strategy=MemoryEvictionStrategy.COMPOSITE,
            )
        super().__init__(config)
        self._shared_config = shared_config or SharedMemoryConfig()
        self._entries: Dict[str, SharedEntry] = {}
        self._namespace_index: Dict[str, Set[str]] = defaultdict(set)
        self._agent_entries: Dict[str, Set[str]] = defaultdict(set)
        self._agents: Dict[str, AgentInfo] = {}
        self._locks: Dict[str, ReadWriteLock] = defaultdict(ReadWriteLock)
        self._global_lock = threading.RLock()
        self._change_log: List[ChangeEntry] = []
        self._conflict_resolutions: int = 0
        self._heartbeat_timer: Optional[threading.Timer] = None
        logger.info("SharedMemory initialized (max_agents=%d)", self._shared_config.max_agents)

    def register_agent(self, agent_id: str, name: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        with self._global_lock:
            if len(self._agents) >= self._shared_config.max_agents:
                raise RuntimeError(f"Max agents ({self._shared_config.max_agents}) reached")
            agent = AgentInfo(agent_id=agent_id, name=name, metadata=metadata or {})
            self._agents[agent_id] = agent
            self._start_heartbeat()
            logger.info("Agent registered: %s (%s)", agent_id, name)
        return agent_id

    def unregister_agent(self, agent_id: str) -> bool:
        with self._global_lock:
            agent = self._agents.pop(agent_id, None)
            if agent is None:
                return False
            for ns in agent.namespaces:
                self._namespace_index[ns].discard(f"*:{agent_id}")
            logger.info("Agent unregistered: %s", agent_id)
        return True

    def heartbeat(self, agent_id: str) -> bool:
        with self._global_lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                return False
            agent.heartbeat()
        return True

    def store(
        self,
        key: str,
        value: Any,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "",
        agent_id: Optional[str] = None,
        namespace: Optional[str] = None,
        scope: ShareScope = ShareScope.GLOBAL,
    ) -> MemoryEntry:
        ns = namespace or self._shared_config.default_namespace
        full_key = f"{ns}:{key}"
        agent_id = agent_id or "system"
        lock = self._locks[full_key]
        acquired = lock.acquire_write(agent_id, self._shared_config.write_lock_timeout)
        if not acquired:
            logger.warning("Write lock timeout for %s by %s", full_key, agent_id)
        try:
            old_entry = self._entries.get(full_key)
            old_value = old_entry.value if old_entry else None
            vv = VersionVector()
            if old_entry and self._shared_config.enable_version_vectors:
                vv = old_entry.version_vector
            vv.increment(agent_id)
            shared_entry = SharedEntry(
                key=key,
                value=value,
                namespace=ns,
                owner_agent=agent_id,
                version_vector=vv,
                scope=scope,
                tags=tags or set(),
                metadata=metadata or {},
                ttl_seconds=ttl_seconds,
            )
            self._entries[full_key] = shared_entry
            self._namespace_index[ns].add(full_key)
            self._agent_entries[agent_id].add(full_key)
            agent = self._agents.get(agent_id)
            if agent:
                agent.namespaces.add(ns)
                agent.operations_count += 1
            if self._shared_config.enable_change_log:
                self._log_change(agent_id, ns, key, "store", old_value, value, vv)
        finally:
            lock.release_write()
        return super().store(
            key=full_key,
            value=value,
            priority=priority,
            ttl_seconds=ttl_seconds,
            tags=tags,
            metadata=metadata,
            source=source,
        )

    def retrieve(
        self,
        key: str,
        agent_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> Optional[Any]:
        ns = namespace or self._shared_config.default_namespace
        full_key = f"{ns}:{key}"
        agent_id = agent_id or "system"
        lock = self._locks[full_key]
        acquired = lock.acquire_read(agent_id, self._shared_config.read_lock_timeout)
        if not acquired:
            logger.warning("Read lock timeout for %s by %s", full_key, agent_id)
            return None
        try:
            entry = self._entries.get(full_key)
            if entry is None:
                return None
            if entry.is_expired:
                return None
            entry.access_count += 1
            if self._shared_config.enable_change_log:
                self._log_change(agent_id, ns, key, "retrieve", None, None, entry.version_vector)
            return entry.value
        finally:
            lock.release_read()

    def store_with_conflict_resolution(
        self,
        key: str,
        value: Any,
        agent_id: str,
        namespace: Optional[str] = None,
        scope: ShareScope = ShareScope.GLOBAL,
    ) -> Tuple[bool, Optional[Any]]:
        ns = namespace or self._shared_config.default_namespace
        full_key = f"{ns}:{key}"
        strategy = self._shared_config.conflict_strategy
        lock = self._locks[full_key]
        acquired = lock.acquire_write(agent_id, self._shared_config.write_lock_timeout)
        if not acquired:
            return False, None
        try:
            existing = self._entries.get(full_key)
            if existing is None:
                vv = VersionVector()
                vv.increment(agent_id)
                entry = SharedEntry(
                    key=key, value=value, namespace=ns, owner_agent=agent_id,
                    version_vector=vv, scope=scope,
                )
                self._entries[full_key] = entry
                self._namespace_index[ns].add(full_key)
                self._agent_entries[agent_id].add(full_key)
                return True, None
            resolved_value = self._resolve_conflict(existing, value, agent_id, strategy)
            existing.value = resolved_value
            existing.version_vector.increment(agent_id)
            existing.updated_at = datetime.utcnow()
            existing.owner_agent = agent_id
            self._conflict_resolutions += 1
            self._log_change(agent_id, ns, key, "conflict_resolved", existing.value, value, existing.version_vector)
            return True, resolved_value
        finally:
            lock.release_write()

    def delete(
        self,
        key: str,
        agent_id: Optional[str] = None,
        namespace: Optional[str] = None,
    ) -> bool:
        ns = namespace or self._shared_config.default_namespace
        full_key = f"{ns}:{key}"
        agent_id = agent_id or "system"
        lock = self._locks[full_key]
        acquired = lock.acquire_write(agent_id, self._shared_config.write_lock_timeout)
        if not acquired:
            return False
        try:
            entry = self._entries.pop(full_key, None)
            if entry is None:
                return False
            self._namespace_index[ns].discard(full_key)
            self._agent_entries[entry.owner_agent].discard(full_key)
            if self._shared_config.enable_change_log:
                self._log_change(agent_id, ns, key, "delete", entry.value, None, entry.version_vector)
            return True
        finally:
            lock.release_write()

    def list_namespace(self, namespace: str) -> List[str]:
        keys = self._namespace_index.get(namespace, set())
        result = []
        for full_key in keys:
            entry = self._entries.get(full_key)
            if entry and not entry.is_expired:
                result.append(entry.key)
        return result

    def list_namespaces(self) -> List[str]:
        return list(self._namespace_index.keys())

    def list_agent_keys(self, agent_id: str) -> List[str]:
        keys = self._agent_entries.get(agent_id, set())
        result = []
        for full_key in keys:
            entry = self._entries.get(full_key)
            if entry and not entry.is_expired:
                result.append(entry.key)
        return result

    def get_version(self, key: str, namespace: Optional[str] = None) -> Optional[VersionVector]:
        ns = namespace or self._shared_config.default_namespace
        full_key = f"{ns}:{key}"
        entry = self._entries.get(full_key)
        return entry.version_vector if entry else None

    def get_change_log(
        self,
        agent_id: Optional[str] = None,
        namespace: Optional[str] = None,
        limit: int = 100,
    ) -> List[ChangeEntry]:
        log = self._change_log
        if agent_id:
            log = [c for c in log if c.agent_id == agent_id]
        if namespace:
            log = [c for c in log if c.namespace == namespace]
        return log[-limit:]

    def get_agent_info(self, agent_id: str) -> Optional[AgentInfo]:
        return self._agents.get(agent_id)

    def list_agents(self) -> List[AgentInfo]:
        return list(self._agents.values())

    def get_stale_agents(self) -> List[AgentInfo]:
        return [a for a in self._agents.values() if a.is_stale]

    def get_conflict_stats(self) -> Dict[str, Any]:
        return {
            "total_conflicts_resolved": self._conflict_resolutions,
            "strategy": self._shared_config.conflict_strategy.value,
            "active_agents": len(self._agents),
            "stale_agents": len(self.get_stale_agents()),
        }

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
        namespace: Optional[str] = None,
    ) -> List[MemorySearchResult]:
        results: List[MemorySearchResult] = []
        query_lower = query.lower()
        target_ns = namespace or self._shared_config.default_namespace
        with self._global_lock:
            for full_key, entry in self._entries.items():
                if entry.namespace != target_ns:
                    continue
                if entry.is_expired:
                    continue
                if tags and not entry.tags.intersection(tags):
                    continue
                content = str(entry.value).lower()
                score = 0.0
                if query_lower in content:
                    score = 1.0
                elif any(w in content for w in query_lower.split()):
                    score = 0.5
                if score > 0:
                    base_entry = MemoryEntry(
                        key=full_key,
                        value=entry.to_dict(),
                        memory_type=MemoryType.WORKING,
                        priority=MemoryPriority.NORMAL,
                    )
                    results.append(MemorySearchResult(entry=base_entry, score=score))
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def _resolve_conflict(
        self,
        existing: SharedEntry,
        new_value: Any,
        agent_id: str,
        strategy: ConflictStrategy,
    ) -> Any:
        if strategy == ConflictStrategy.LAST_WRITE:
            return new_value
        elif strategy == ConflictStrategy.FIRST_WRITE:
            return existing.value
        elif strategy == ConflictStrategy.MERGE:
            if isinstance(existing.value, dict) and isinstance(new_value, dict):
                merged = dict(existing.value)
                merged.update(new_value)
                return merged
            return new_value
        elif strategy == ConflictStrategy.VERSION_VECTOR:
            new_vv = VersionVector()
            new_vv.increment(agent_id)
            if new_vv.is_newer_than(existing.version_vector):
                return new_value
            return existing.value
        elif strategy == ConflictStrategy.AGENT_PRIORITY:
            existing_agent = self._agents.get(existing.owner_agent)
            new_agent = self._agents.get(agent_id)
            if new_agent and existing_agent:
                existing_priority = existing_agent.metadata.get("priority", 0)
                new_priority = new_agent.metadata.get("priority", 0)
                return new_value if new_priority >= existing_priority else existing.value
            return new_value
        return new_value

    def _log_change(
        self,
        agent_id: str,
        namespace: str,
        key: str,
        operation: str,
        old_value: Optional[Any],
        new_value: Optional[Any],
        version_vector: VersionVector,
    ) -> None:
        entry = ChangeEntry(
            change_id=str(uuid.uuid4()),
            agent_id=agent_id,
            namespace=namespace,
            key=key,
            operation=operation,
            timestamp=datetime.utcnow(),
            old_value=old_value,
            new_value=new_value,
            version=version_vector.versions.get(agent_id, 0),
        )
        self._change_log.append(entry)
        if len(self._change_log) > self._shared_config.max_change_log_size:
            self._change_log = self._change_log[-self._shared_config.max_change_log_size:]

    def _start_heartbeat(self) -> None:
        if self._heartbeat_timer is not None:
            return
        def _heartbeat():
            with self._global_lock:
                stale = [a.agent_id for a in self._agents.values() if a.is_stale]
                if stale:
                    logger.warning("Stale agents detected: %s", stale)
            self._heartbeat_timer = None
            self._start_heartbeat()
        self._heartbeat_timer = threading.Timer(
            self._shared_config.heartbeat_interval, _heartbeat
        )
        self._heartbeat_timer.daemon = True
        self._heartbeat_timer.start()

    def _compute_stats(self) -> MemoryStats:
        stats = MemoryStats()
        stats.total_entries = len(self._entries)
        for entry in self._entries.values():
            ns = entry.namespace
            stats.entries_by_type[ns] = stats.entries_by_type.get(ns, 0) + 1
        return stats

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["shared_entries"] = {
            k: e.to_dict() for k, e in self._entries.items()
        }
        base["agents"] = {aid: a.to_dict() for aid, a in self._agents.items()}
        base["namespaces"] = self.list_namespaces()
        base["conflict_stats"] = self.get_conflict_stats()
        return base

    def __repr__(self) -> str:
        return (
            f"SharedMemory("
            f"entries={len(self._entries)}, "
            f"agents={len(self._agents)}, "
            f"namespaces={len(self._namespace_index)}, "
            f"conflicts={self._conflict_resolutions})"
        )
