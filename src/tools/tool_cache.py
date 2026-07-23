"""
Tool result caching with invalidation, cache warming, and statistics.

The :class:`ToolCache` transparently caches tool execution results,
reducing redundant calls and improving latency for repeated or
predictable workloads.  Features include:

* **TTL-based expiration** — entries expire after a configurable duration.
* **LRU eviction** — least-recently-used entries evicted when capacity reached.
* **Pattern-based invalidation** — invalidate by tool name, tag, or glob.
* **Cache warming** — pre-populate cache for known hot paths.
* **Cache statistics** — hit rate, miss rate, eviction count, memory usage.
* **Deterministic keys** — cache keys derived from tool name + sorted params.
"""

from __future__ import annotations

import collections
import fnmatch
import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    ResultStatus,
    ToolContext,
    ToolResult,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Cache entry
# ---------------------------------------------------------------------------


@dataclass
class CacheEntry:
    """A single cached tool result.

    Attributes:
        key: Cache key (deterministic hash).
        result: The cached ToolResult.
        created_at: Timestamp when entry was created.
        ttl_seconds: Time-to-live in seconds (0 = no expiry).
        access_count: Number of times this entry has been read.
        last_accessed: Timestamp of most recent access.
        tags: Optional tags for group invalidation.
        cost_usd: Estimated cost of the original execution.
    """

    key: str
    result: ToolResult
    created_at: float = field(default_factory=time.time)
    ttl_seconds: float = 300.0
    access_count: int = 0
    last_accessed: float = field(default_factory=time.time)
    tags: Set[str] = field(default_factory=set)
    cost_usd: float = 0.0

    @property
    def is_expired(self) -> bool:
        if self.ttl_seconds <= 0:
            return False
        return (time.time() - self.created_at) > self.ttl_seconds

    @property
    def age_seconds(self) -> float:
        return time.time() - self.created_at

    @property
    def idle_seconds(self) -> float:
        return time.time() - self.last_accessed

    def touch(self) -> None:
        self.access_count += 1
        self.last_accessed = time.time()


# ---------------------------------------------------------------------------
# Cache statistics
# ---------------------------------------------------------------------------


@dataclass
class CacheStats:
    """Rolling statistics for the cache."""

    hits: int = 0
    misses: int = 0
    evictions: int = 0
    invalidations: int = 0
    total_entries: int = 0
    total_cost_saved_usd: float = 0.0
    _recent_hit_latencies: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=200)
    )

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0

    @property
    def miss_rate(self) -> float:
        return 1.0 - self.hit_rate

    @property
    def avg_hit_latency_us(self) -> float:
        if not self._recent_hit_latencies:
            return 0.0
        return sum(self._recent_hit_latencies) / len(self._recent_hit_latencies)

    def record_hit(self, latency_us: float) -> None:
        self.hits += 1
        self._recent_hit_latencies.append(latency_us)

    def record_miss(self) -> None:
        self.misses += 1

    def record_eviction(self) -> None:
        self.evictions += 1

    def record_invalidation(self, count: int = 1) -> None:
        self.invalidations += count

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "invalidations": self.invalidations,
            "total_entries": self.total_entries,
            "hit_rate": round(self.hit_rate, 4),
            "miss_rate": round(self.miss_rate, 4),
            "avg_hit_latency_us": round(self.avg_hit_latency_us, 2),
            "total_cost_saved_usd": round(self.total_cost_saved_usd, 6),
        }


# ---------------------------------------------------------------------------
# Cache key generation
# ---------------------------------------------------------------------------


def make_cache_key(
    tool_name: str,
    params: Dict[str, Any],
    context: Optional[ToolContext] = None,
) -> str:
    """Generate a deterministic cache key from tool name and parameters.

    The key is a SHA-256 hash (16 chars) of the canonical JSON representation.
    Context is excluded by default (same params = same cache entry regardless
    of caller).
    """
    canonical = json.dumps(
        {"tool": tool_name, "params": params},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def make_cache_key_with_context(
    tool_name: str,
    params: Dict[str, Any],
    context: ToolContext,
) -> str:
    """Cache key that includes caller identity (per-user caching)."""
    canonical = json.dumps(
        {
            "tool": tool_name,
            "params": params,
            "caller": context.caller_id,
            "session": context.session_id,
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Tool Cache
# ---------------------------------------------------------------------------


class ToolCache:
    """LRU TTL cache for tool execution results.

    Usage::

        cache = ToolCache(max_entries=1000, default_ttl=300.0)

        # Check cache before execution
        cached = cache.get(tool_name, params)
        if cached is not None:
            return cached

        # Execute tool, then cache result
        result = await executor.run(tool_name, params, context)
        cache.set(tool_name, params, result, ttl=60.0)
    """

    def __init__(
        self,
        *,
        max_entries: int = 1000,
        default_ttl: float = 300.0,
        per_user: bool = False,
        cost_models: Optional[Dict[str, float]] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._entries: Dict[str, CacheEntry] = {}
        self._access_order: collections.deque = collections.deque()
        self._max_entries = max_entries
        self._default_ttl = default_ttl
        self._per_user = per_user
        self._cost_models = cost_models or {}
        self._stats = CacheStats()
        self._logger = logging.getLogger("tools.cache")

    # ---- get / set ----

    def get(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[ToolContext] = None,
    ) -> Optional[ToolResult]:
        """Look up a cached result.

        Returns None on cache miss or expired entry.
        """
        key = self._make_key(tool_name, params, context)
        start = time.monotonic()

        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._stats.record_miss()
                return None

            if entry.is_expired:
                self._remove_entry(key)
                self._stats.record_miss()
                return None

            entry.touch()
            self._promote(key)
            self._stats.record_hit(
                (time.monotonic() - start) * 1_000_000
            )

            self._logger.debug(
                "Cache hit: %s (age=%.1fs, accesses=%d)",
                tool_name,
                entry.age_seconds,
                entry.access_count,
            )
            return entry.result

    def set(
        self,
        tool_name: str,
        params: Dict[str, Any],
        result: ToolResult,
        *,
        ttl: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        context: Optional[ToolContext] = None,
    ) -> None:
        """Store a result in the cache."""
        if not result.success:
            return  # don't cache failures

        key = self._make_key(tool_name, params, context)
        effective_ttl = ttl if ttl is not None else self._default_ttl

        cost = self._cost_models.get(tool_name, 0.0)

        entry = CacheEntry(
            key=key,
            result=result,
            ttl_seconds=effective_ttl,
            tags=tags or set(),
            cost_usd=cost,
        )

        with self._lock:
            if key in self._entries:
                self._promote(key)
            else:
                self._evict_if_needed()

            self._entries[key] = entry
            self._access_order.append(key)
            self._stats.total_entries = len(self._entries)
            self._stats.total_cost_saved_usd += cost

            self._logger.debug(
                "Cache set: %s (ttl=%.0fs, tags=%s)",
                tool_name,
                effective_ttl,
                sorted(tags) if tags else "none",
            )

    def has(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[ToolContext] = None,
    ) -> bool:
        """Check if a result is cached (without retrieving it)."""
        key = self._make_key(tool_name, params, context)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            if entry.is_expired:
                self._remove_entry(key)
                return False
            return True

    # ---- invalidation ----

    def invalidate(
        self,
        tool_name: Optional[str] = None,
        pattern: Optional[str] = None,
        tags: Optional[Set[str]] = None,
    ) -> int:
        """Remove entries matching the given criteria.

        Returns the number of entries removed.

        Invalidation strategies:
        - ``tool_name``: remove all entries for a specific tool.
        - ``pattern``: glob pattern matched against cache keys.
        - ``tags``: remove entries with any of the given tags.
        """
        removed = 0

        with self._lock:
            keys_to_remove: List[str] = []

            for key, entry in self._entries.items():
                should_remove = False

                if tool_name and entry.result.tool_name == tool_name:
                    should_remove = True

                if pattern and fnmatch.fnmatch(key, pattern):
                    should_remove = True

                if tags and entry.tags & tags:
                    should_remove = True

                if should_remove:
                    keys_to_remove.append(key)

            for key in keys_to_remove:
                self._remove_entry(key)
                removed += 1

            self._stats.record_invalidation(removed)
            self._stats.total_entries = len(self._entries)

        if removed:
            self._logger.info(
                "Invalidated %d cache entries (tool=%s, pattern=%s, tags=%s)",
                removed,
                tool_name,
                pattern,
                sorted(tags) if tags else "none",
            )
        return removed

    def invalidate_all(self) -> int:
        """Clear the entire cache."""
        with self._lock:
            count = len(self._entries)
            self._entries.clear()
            self._access_order.clear()
            self._stats.record_invalidation(count)
            self._stats.total_entries = 0
        self._logger.info("Cache cleared (%d entries removed)", count)
        return count

    # ---- cache warming ----

    async def warm(
        self,
        tool_name: str,
        param_batches: List[Dict[str, Any]],
        executor_fn: Callable[[Dict[str, Any]], Any],
        *,
        ttl: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        concurrency: int = 4,
    ) -> int:
        """Pre-populate cache by executing a tool with known parameter sets.

        Args:
            tool_name: Tool to warm the cache for.
            param_batches: List of parameter dicts to execute.
            executor_fn: Async callable that runs the tool and returns a ToolResult.
            ttl: Cache TTL for warmed entries.
            tags: Tags to apply to warmed entries.
            concurrency: Max concurrent warm-up executions.

        Returns:
            Number of entries successfully warmed.
        """
        import asyncio

        sem = asyncio.Semaphore(concurrency)
        warmed = 0

        async def _warm_one(params: Dict[str, Any]) -> None:
            nonlocal warmed
            async with sem:
                try:
                    result = await executor_fn(params)
                    if result.success:
                        self.set(
                            tool_name,
                            params,
                            result,
                            ttl=ttl,
                            tags=tags,
                        )
                        warmed += 1
                except Exception as exc:
                    self._logger.warning(
                        "Cache warm failed for %s: %s", tool_name, exc
                    )

        await asyncio.gather(
            *[_warm_one(p) for p in param_batches],
            return_exceptions=True,
        )

        self._logger.info(
            "Cache warmed: %d/%d entries for '%s'",
            warmed,
            len(param_batches),
            tool_name,
        )
        return warmed

    # ---- statistics ----

    def stats(self) -> CacheStats:
        """Return current cache statistics."""
        with self._lock:
            self._stats.total_entries = len(self._entries)
            return self._stats

    def get_entries(
        self,
        tool_name: Optional[str] = None,
        expired: Optional[bool] = None,
        limit: int = 100,
    ) -> List[CacheEntry]:
        """Query cache entries with optional filters."""
        with self._lock:
            entries = list(self._entries.values())

        if tool_name:
            entries = [e for e in entries if e.result.tool_name == tool_name]
        if expired is not None:
            entries = [e for e in entries if e.is_expired == expired]

        entries.sort(key=lambda e: e.last_accessed, reverse=True)
        return entries[:limit]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize cache state for inspection."""
        with self._lock:
            entries = [
                {
                    "key": e.key,
                    "tool_name": e.result.tool_name,
                    "created_at": e.created_at,
                    "age_seconds": round(e.age_seconds, 1),
                    "ttl_seconds": e.ttl_seconds,
                    "access_count": e.access_count,
                    "is_expired": e.is_expired,
                    "tags": sorted(e.tags),
                }
                for e in self._entries.values()
            ]
        return {
            "stats": self._stats.to_dict(),
            "entries": entries,
        }

    # ---- lifecycle ----

    def cleanup_expired(self) -> int:
        """Remove all expired entries. Returns count removed."""
        removed = 0
        with self._lock:
            expired_keys = [
                key
                for key, entry in self._entries.items()
                if entry.is_expired
            ]
            for key in expired_keys:
                self._remove_entry(key)
                removed += 1
            self._stats.record_invalidation(removed)
            self._stats.total_entries = len(self._entries)
        if removed:
            self._logger.info("Cleaned up %d expired cache entries", removed)
        return removed

    def resize(self, new_max: int) -> int:
        """Change max entries, evicting if necessary. Returns evicted count."""
        evicted = 0
        with self._lock:
            self._max_entries = new_max
            while len(self._entries) > self._max_entries:
                self._evict_oldest()
                evicted += 1
        return evicted

    # ---- internal ----

    def _make_key(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[ToolContext] = None,
    ) -> str:
        if self._per_user and context:
            return make_cache_key_with_context(tool_name, params, context)
        return make_cache_key(tool_name, params)

    def _promote(self, key: str) -> None:
        """Move key to the end of the access order (most recently used)."""
        try:
            self._access_order.remove(key)
        except ValueError:
            pass
        self._access_order.append(key)

    def _evict_if_needed(self) -> None:
        while len(self._entries) >= self._max_entries:
            self._evict_oldest()

    def _evict_oldest(self) -> None:
        """Evict the least recently used entry."""
        if not self._access_order:
            return
        oldest_key = self._access_order.popleft()
        self._remove_entry(oldest_key)
        self._stats.record_eviction()

    def _remove_entry(self, key: str) -> None:
        self._entries.pop(key, None)
        try:
            self._access_order.remove(key)
        except ValueError:
            pass
