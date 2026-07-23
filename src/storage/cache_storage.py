"""Cache storage layer.

Provides a high-performance in-memory cache with configurable eviction policies
(LRU, LFU, TTL), cache warming, invalidation patterns, write-through/write-behind
modes, and comprehensive statistics. Wraps any BaseStorage backend as an optional
persistence layer.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from .base import (
    BaseStorage,
    BatchResult,
    QueryFilter,
    QueryResult,
    StorageConfig,
    StorageError,
    StorageNotFoundError,
    StorageRecord,
    StorageStatus,
    StorageType,
)

logger = logging.getLogger(__name__)


class EvictionPolicy(Enum):
    LRU = "lru"
    LFU = "lfu"
    TTL = "ttl"
    FIFO = "fifo"


class WriteMode(Enum):
    WRITE_THROUGH = "write_through"
    WRITE_BEHIND = "write_behind"
    WRITE_AROUND = "write_around"


@dataclass
class CacheEntry:
    key: str
    value: Any
    created_at: float = field(default_factory=time.monotonic)
    last_accessed: float = field(default_factory=time.monotonic)
    access_count: int = 0
    ttl_seconds: Optional[float] = None
    size_bytes: int = 0

    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        return (time.monotonic() - self.created_at) > self.ttl_seconds

    @property
    def age_seconds(self) -> float:
        return time.monotonic() - self.created_at

    @property
    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_accessed


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    evictions: int = 0
    invalidations: int = 0
    writes: int = 0
    writes_behind: int = 0
    warming_count: int = 0
    total_size_bytes: int = 0
    peak_size_bytes: int = 0
    avg_hit_latency_ms: float = 0.0
    avg_miss_latency_ms: float = 0.0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0

    @property
    def miss_rate(self) -> float:
        return 1.0 - self.hit_rate

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "invalidations": self.invalidations,
            "writes": self.writes,
            "writes_behind": self.writes_behind,
            "warming_count": self.warming_count,
            "hit_rate": round(self.hit_rate, 4),
            "miss_rate": round(self.miss_rate, 4),
            "total_size_bytes": self.total_size_bytes,
            "peak_size_bytes": self.peak_size_bytes,
            "avg_hit_latency_ms": round(self.avg_hit_latency_ms, 3),
            "avg_miss_latency_ms": round(self.avg_miss_latency_ms, 3),
        }


class CacheStorage(BaseStorage):
    """In-memory cache with configurable eviction and write modes.

    Supports LRU, LFU, TTL, and FIFO eviction policies. Can operate in
    write-through, write-behind, or write-around modes when backed by
    a persistent storage backend.

    Args:
        config: Optional storage configuration.
        max_size: Maximum number of entries in the cache.
        eviction_policy: Eviction algorithm to use.
        write_mode: How writes propagate to the backend.
        backend: Optional persistent backend for write-through/behind.
        default_ttl: Default time-to-live in seconds for cache entries.
        enable_warming: Whether to warm cache on connect.
        warming_keys: Keys to preload during cache warming.
    """

    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        max_size: int = 10000,
        eviction_policy: EvictionPolicy = EvictionPolicy.LRU,
        write_mode: WriteMode = WriteMode.WRITE_THROUGH,
        backend: Optional[BaseStorage] = None,
        default_ttl: Optional[float] = None,
        enable_warming: bool = False,
        warming_keys: Optional[List[str]] = None,
    ) -> None:
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.CACHE,
                backend="memory",
            )
        super().__init__(config)
        self._max_size = max_size
        self._eviction_policy = eviction_policy
        self._write_mode = write_mode
        self._backend = backend
        self._default_ttl = default_ttl
        self._enable_warming = enable_warming
        self._warming_keys = warming_keys or []

        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()
        self._access_freq: Dict[str, int] = defaultdict(int)
        self._cache_stats = CacheStats()
        self._pending_writes: asyncio.Queue[Tuple[str, Any, Optional[float]]] = asyncio.Queue()
        self._flush_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._invalidation_patterns: List[Tuple[str, Callable]] = []

    @property
    def cache_stats(self) -> CacheStats:
        return self._cache_stats

    @property
    def size(self) -> int:
        return len(self._entries)

    async def connect(self) -> None:
        if self._backend and not self._backend.is_connected:
            await self._backend.connect()
        if self._write_mode == WriteMode.WRITE_BEHIND:
            self._flush_task = asyncio.create_task(self._flush_loop())
        if self._enable_warming:
            await self._warm_cache()
        self._connected = True
        logger.info(
            "CacheStorage connected: max_size=%d, policy=%s, write_mode=%s",
            self._max_size, self._eviction_policy.value, self._write_mode.value,
        )

    async def disconnect(self) -> None:
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
        if self._write_mode == WriteMode.WRITE_BEHIND:
            await self._drain_pending_writes()
        self._connected = False
        logger.info("CacheStorage disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected:
            return StorageStatus.UNHEALTHY
        if self._backend:
            return await self._backend.health_check()
        return StorageStatus.HEALTHY

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.monotonic()
        async with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                if entry.is_expired():
                    self._remove_entry(key)
                    self._cache_stats.misses += 1
                    latency = (time.monotonic() - start) * 1000
                    self._cache_stats.avg_miss_latency_ms = self._update_avg(
                        self._cache_stats.avg_miss_latency_ms,
                        self._cache_stats.misses,
                        latency,
                    )
                    return None
                entry.last_accessed = time.monotonic()
                entry.access_count += 1
                self._access_freq[key] += 1
                self._entries.move_to_end(key)
                self._cache_stats.hits += 1
                latency = (time.monotonic() - start) * 1000
                self._cache_stats.avg_hit_latency_ms = self._update_avg(
                    self._cache_stats.avg_hit_latency_ms,
                    self._cache_stats.hits,
                    latency,
                )
                self._notify_read(key)
                return StorageRecord(
                    key=key,
                    value=entry.value,
                    created_at=datetime.fromtimestamp(entry.created_at),
                    updated_at=datetime.fromtimestamp(entry.last_accessed),
                )
            self._cache_stats.misses += 1
            latency = (time.monotonic() - start) * 1000
            self._cache_stats.avg_miss_latency_ms = self._update_avg(
                self._cache_stats.avg_miss_latency_ms,
                self._cache_stats.misses,
                latency,
            )
            if self._backend:
                record = await self._backend.get(key)
                if record is not None:
                    await self._put_to_cache(key, record.value, self._default_ttl)
                return record
            return None

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        effective_ttl = ttl_seconds or self._default_ttl
        await self._put_to_cache(key, value, effective_ttl)

        if self._write_mode == WriteMode.WRITE_THROUGH and self._backend:
            record = await self._backend.put(key, value, ttl_seconds=ttl_seconds, metadata=metadata)
        elif self._write_mode == WriteMode.WRITE_BEHIND:
            await self._pending_writes.put((key, value, ttl_seconds))
            self._cache_stats.writes_behind += 1
            record = StorageRecord(
                key=key,
                value=value,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
                expires_at=(
                    datetime.utcnow() + timedelta(seconds=effective_ttl)
                    if effective_ttl
                    else None
                ),
                metadata=metadata or {},
            )
        else:
            record = StorageRecord(
                key=key,
                value=value,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
                expires_at=(
                    datetime.utcnow() + timedelta(seconds=effective_ttl)
                    if effective_ttl
                    else None
                ),
                metadata=metadata or {},
            )

        self._cache_stats.writes += 1
        self._notify_write(key, value)
        self._track_write(key, 0.0)
        return record

    async def delete(self, key: str) -> bool:
        removed = False
        async with self._lock:
            if key in self._entries:
                self._remove_entry(key)
                removed = True
                self._cache_stats.invalidations += 1
        if self._backend:
            backend_removed = await self._backend.delete(key)
            removed = removed or backend_removed
        if removed:
            self._notify_delete(key)
        return removed

    async def exists(self, key: str) -> bool:
        async with self._lock:
            if key in self._entries:
                entry = self._entries[key]
                if entry.is_expired():
                    self._remove_entry(key)
                    return False
                return True
        if self._backend:
            return await self._backend.exists(key)
        return False

    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        records: List[StorageRecord] = []
        async with self._lock:
            for key, entry in self._entries.items():
                if prefix and not key.startswith(prefix):
                    continue
                if cursor and key <= cursor:
                    continue
                if entry.is_expired():
                    continue
                records.append(StorageRecord(
                    key=key,
                    value=entry.value,
                    created_at=datetime.fromtimestamp(entry.created_at),
                    updated_at=datetime.fromtimestamp(entry.last_accessed),
                ))
                if len(records) >= limit + 1:
                    break
        has_more = len(records) > limit
        records = records[:limit]
        next_cursor = records[-1].key if records and has_more else None
        return QueryResult(
            records=records,
            total_count=self.size,
            has_more=has_more,
            cursor=next_cursor,
        )

    async def _execute_query(
        self,
        filters: Optional[List[QueryFilter]],
        limit: int,
        offset: int,
        order_by: Optional[str],
        order_desc: bool,
    ) -> QueryResult:
        records: List[StorageRecord] = []
        async with self._lock:
            for key, entry in self._entries.items():
                if entry.is_expired():
                    continue
                record = StorageRecord(
                    key=key,
                    value=entry.value,
                    created_at=datetime.fromtimestamp(entry.created_at),
                    updated_at=datetime.fromtimestamp(entry.last_accessed),
                )
                if filters and not all(f.matches(record) for f in filters):
                    continue
                records.append(record)
        if order_by:
            reverse = order_desc
            if order_by == "key":
                records.sort(key=lambda r: r.key, reverse=reverse)
            elif order_by == "created_at":
                records.sort(key=lambda r: r.created_at, reverse=reverse)
        total = len(records)
        paginated = records[offset: offset + limit]
        return QueryResult(
            records=paginated,
            total_count=total,
            has_more=(offset + limit) < total,
        )

    async def invalidate_pattern(self, pattern: str) -> int:
        """Remove all cache entries whose keys match a prefix or pattern.

        Args:
            pattern: Key prefix or glob-like pattern to match.

        Returns:
            Number of entries invalidated.
        """
        count = 0
        async with self._lock:
            keys_to_remove = [
                k for k in self._entries
                if k.startswith(pattern) or pattern in k
            ]
            for key in keys_to_remove:
                self._remove_entry(key)
                count += 1
        self._cache_stats.invalidations += count
        logger.info("Invalidated %d cache entries matching '%s'", count, pattern)
        return count

    async def invalidate_all(self) -> int:
        """Clear the entire cache.

        Returns:
            Number of entries removed.
        """
        count = self.size
        async with self._lock:
            self._entries.clear()
            self._access_freq.clear()
            self._cache_stats.total_size_bytes = 0
        self._cache_stats.invalidations += count
        logger.info("Cache cleared: %d entries removed", count)
        return count

    async def warm_cache(self, keys: Optional[List[str]] = None) -> int:
        """Preload entries from the backend into the cache.

        Args:
            keys: Specific keys to warm. If None, uses configured warming_keys.

        Returns:
            Number of entries warmed.
        """
        warm_keys = keys or self._warming_keys
        if not warm_keys or not self._backend:
            return 0
        count = 0
        for key in warm_keys:
            try:
                record = await self._backend.get(key)
                if record is not None:
                    await self._put_to_cache(key, record.value, self._default_ttl)
                    count += 1
            except Exception as e:
                logger.warning("Cache warming failed for key '%s': %s", key, e)
        self._cache_stats.warming_count += count
        logger.info("Cache warmed: %d entries loaded", count)
        return count

    async def get_or_load(
        self,
        key: str,
        loader: Callable[..., Any],
        ttl_seconds: Optional[float] = None,
        **loader_kwargs: Any,
    ) -> StorageRecord:
        """Get from cache, or load via callback and cache the result.

        Args:
            key: Cache key.
            loader: Async callable that returns the value on cache miss.
            ttl_seconds: TTL for the cached entry.
            **loader_kwargs: Arguments passed to the loader.

        Returns:
            StorageRecord with the cached or freshly loaded value.
        """
        record = await self.get(key)
        if record is not None:
            return record
        value = await loader(**loader_kwargs)
        return await self.put(key, value, ttl_seconds=ttl_seconds)

    def register_invalidation_hook(self, pattern: str, callback: Callable) -> None:
        """Register a callback to be invoked when entries matching pattern are invalidated.

        Args:
            pattern: Key pattern to watch.
            callback: Async callable receiving (key, value).
        """
        self._invalidation_patterns.append((pattern, callback))
        logger.info("Registered invalidation hook for pattern '%s'", pattern)

    def get_stats(self) -> Dict[str, Any]:
        """Get comprehensive cache statistics.

        Returns:
            Dictionary with cache stats, hit rates, and capacity info.
        """
        stats = self._cache_stats.to_dict()
        stats["current_size"] = self.size
        stats["max_size"] = self._max_size
        stats["capacity_used"] = self.size / self._max_size if self._max_size > 0 else 0
        stats["eviction_policy"] = self._eviction_policy.value
        stats["write_mode"] = self._write_mode.value
        stats["pending_writes"] = self._pending_writes.qsize()
        if self._entries:
            ages = [e.age_seconds for e in self._entries.values()]
            stats["avg_entry_age_seconds"] = sum(ages) / len(ages)
            stats["oldest_entry_seconds"] = max(ages)
        return stats

    async def _put_to_cache(
        self, key: str, value: Any, ttl: Optional[float]
    ) -> None:
        async with self._lock:
            if key in self._entries:
                old_size = self._entries[key].size_bytes
                self._cache_stats.total_size_bytes -= old_size
            size_bytes = self._estimate_size(value)
            entry = CacheEntry(
                key=key,
                value=value,
                ttl_seconds=ttl,
                size_bytes=size_bytes,
            )
            self._entries[key] = entry
            self._entries.move_to_end(key)
            self._access_freq[key] += 1
            self._cache_stats.total_size_bytes += size_bytes
            if self._cache_stats.total_size_bytes > self._cache_stats.peak_size_bytes:
                self._cache_stats.peak_size_bytes = self._cache_stats.total_size_bytes
            while len(self._entries) > self._max_size:
                self._evict_one()

    def _evict_one(self) -> None:
        if not self._entries:
            return
        if self._eviction_policy == EvictionPolicy.LRU:
            key, _ = self._entries.popitem(last=False)
        elif self._eviction_policy == EvictionPolicy.LFU:
            key = min(self._entries, key=lambda k: self._access_freq.get(k, 0))
            entry = self._entries.pop(key)
            self._cache_stats.total_size_bytes -= entry.size_bytes
            del self._access_freq[key]
            self._cache_stats.evictions += 1
            return
        elif self._eviction_policy == EvictionPolicy.TTL:
            oldest_key = max(
                self._entries,
                key=lambda k: self._entries[k].age_seconds,
            )
            key = oldest_key
            entry = self._entries.pop(key)
            self._cache_stats.total_size_bytes -= entry.size_bytes
            self._cache_stats.evictions += 1
            return
        elif self._eviction_policy == EvictionPolicy.FIFO:
            key, entry = self._entries.popitem(last=False)
            self._cache_stats.total_size_bytes -= entry.size_bytes
            self._cache_stats.evictions += 1
            return
        else:
            key, entry = self._entries.popitem(last=False)
        self._cache_stats.total_size_bytes -= entry.size_bytes
        self._cache_stats.evictions += 1

    def _remove_entry(self, key: str) -> None:
        if key in self._entries:
            entry = self._entries.pop(key)
            self._cache_stats.total_size_bytes -= entry.size_bytes
            self._access_freq.pop(key, None)

    async def _flush_loop(self) -> None:
        while True:
            try:
                key, value, ttl = await asyncio.wait_for(
                    self._pending_writes.get(), timeout=1.0
                )
                if self._backend:
                    await self._backend.put(key, value, ttl_seconds=ttl)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Write-behind flush failed: %s", e)

    async def _drain_pending_writes(self) -> None:
        while not self._pending_writes.empty():
            try:
                key, value, ttl = self._pending_writes.get_nowait()
                if self._backend:
                    await self._backend.put(key, value, ttl_seconds=ttl)
            except asyncio.QueueEmpty:
                break
            except Exception as e:
                logger.warning("Drain pending write failed: %s", e)

    async def _warm_cache(self) -> None:
        if self._warming_keys:
            await self.warm_cache(self._warming_keys)

    @staticmethod
    def _estimate_size(value: Any) -> int:
        if isinstance(value, (str, bytes)):
            return len(value)
        elif isinstance(value, dict):
            return sum(len(str(k)) + len(str(v)) for k, v in value.items())
        elif isinstance(value, (list, tuple)):
            return sum(len(str(item)) for item in value)
        return len(str(value))

    @staticmethod
    def _update_avg(current_avg: float, count: int, new_value: float) -> float:
        if count <= 0:
            return new_value
        return ((current_avg * (count - 1)) + new_value) / count

    def __len__(self) -> int:
        return self.size

    def __contains__(self, key: str) -> bool:
        return key in self._entries

    def __repr__(self) -> str:
        return (
            f"CacheStorage(max_size={self._max_size}, "
            f"policy={self._eviction_policy.value}, "
            f"size={self.size}, "
            f"hit_rate={self._cache_stats.hit_rate:.2%})"
        )
