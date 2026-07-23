"""
Caching utilities for the Multi-Agent Engineering System.

Provides LRU cache, TTL-based cache, disk-backed cache, cache decorators,
and cache statistics tracking.  Designed for use across agent pipelines,
tool result memoization, and API response caching.
"""

from __future__ import annotations

import collections
import functools
import hashlib
import json
import logging
import os
import pickle
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Generic, Hashable, Optional, TypeVar, Union

logger = logging.getLogger(__name__)

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")


# ---------------------------------------------------------------------------
# Cache statistics
# ---------------------------------------------------------------------------

@dataclass
class CacheStats:
    """Tracks hit/miss/eviction counts for a cache instance."""

    hits: int = 0
    misses: int = 0
    evictions: int = 0
    puts: int = 0
    size: int = 0
    max_size: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0

    def reset(self) -> None:
        self.hits = 0
        self.misses = 0
        self.evictions = 0
        self.puts = 0
        self.size = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "puts": self.puts,
            "size": self.size,
            "max_size": self.max_size,
            "hit_rate": round(self.hit_rate, 4),
        }


# ---------------------------------------------------------------------------
# LRU Cache (thread-safe, ordered-dict based)
# ---------------------------------------------------------------------------

class LRUCache(Generic[K, V]):
    """Thread-safe Least Recently Used cache with bounded size.

    Parameters
    ----------
    max_size:
        Maximum number of entries.  When exceeded, the least recently
        used entry is evicted.

    Examples
    --------
    >>> cache = LRUCache[str, int](max_size=3)
    >>> cache.put("a", 1)
    >>> cache.put("b", 2)
    >>> cache.get("a")  # 1
    >>> cache.put("c", 3)
    >>> cache.put("d", 4)  # evicts "b" (least recently used)
    >>> cache.get("b")  # None
    """

    def __init__(self, max_size: int = 128) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._max_size = max_size
        self._data: collections.OrderedDict[K, V] = collections.OrderedDict()
        self._lock = threading.Lock()
        self._stats = CacheStats(max_size=max_size)

    # -- public API ---------------------------------------------------------

    def get(self, key: K) -> Optional[V]:
        """Return value for *key* or ``None``.  Moves entry to most-recent."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self._stats.hits += 1
                return self._data[key]
            self._stats.misses += 1
            return None

    def get_or_put(self, key: K, default: V) -> V:
        """Return cached value or insert and return *default*."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self._stats.hits += 1
                return self._data[key]
            self._data[key] = default
            self._data.move_to_end(key)
            self._stats.puts += 1
            self._stats.misses += 1
            self._evict_if_needed()
            return default

    def put(self, key: K, value: V) -> None:
        """Insert or update *key* with *value*."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = value
            self._stats.puts += 1
            self._evict_if_needed()

    def evict(self, key: K) -> bool:
        """Remove *key* if present.  Returns ``True`` if removed."""
        with self._lock:
            if key in self._data:
                del self._data[key]
                self._stats.evictions += 1
                return True
            return False

    def contains(self, key: K) -> bool:
        with self._lock:
            return key in self._data

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._stats.reset()
            self._stats.max_size = self._max_size

    def keys(self) -> list[K]:
        with self._lock:
            return list(self._data.keys())

    def values(self) -> list[V]:
        with self._lock:
            return list(self._data.values())

    def items(self) -> list[tuple[K, V]]:
        with self._lock:
            return list(self._data.items())

    def peek(self, key: K) -> Optional[V]:
        """Return value without updating access order."""
        with self._lock:
            return self._data.get(key)

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._data)

    @property
    def stats(self) -> CacheStats:
        with self._lock:
            self._stats.size = len(self._data)
            self._stats.max_size = self._max_size
            return self._stats

    # -- internal -----------------------------------------------------------

    def _evict_if_needed(self) -> None:
        while len(self._data) > self._max_size:
            self._data.popitem(last=False)
            self._stats.evictions += 1

    def __len__(self) -> int:
        return self.size

    def __contains__(self, key: K) -> bool:
        return self.contains(key)

    def __repr__(self) -> str:
        return f"LRUCache(size={self.size}, max_size={self._max_size})"


# ---------------------------------------------------------------------------
# TTL Cache (time-to-live based expiration)
# ---------------------------------------------------------------------------

class TTLCache(Generic[K, V]):
    """Cache where entries expire after a configurable TTL.

    Expired entries are lazily removed on access and periodically via
    ``cleanup()``.

    Parameters
    ----------
    max_size:
        Maximum entries before LRU eviction.
    default_ttl:
        Default time-to-live in seconds.
    """

    def __init__(
        self,
        max_size: int = 256,
        default_ttl: float = 300.0,
    ) -> None:
        self._max_size = max_size
        self._default_ttl = default_ttl
        self._data: Dict[K, V] = {}
        self._expiry: Dict[K, float] = {}
        self._access_order: collections.OrderedDict[K, None] = collections.OrderedDict()
        self._lock = threading.Lock()
        self._stats = CacheStats(max_size=max_size)

    def get(self, key: K) -> Optional[V]:
        """Return value if present and not expired."""
        with self._lock:
            if key not in self._data:
                self._stats.misses += 1
                return None
            if time.monotonic() > self._expiry[key]:
                self._remove(key)
                self._stats.misses += 1
                return None
            self._access_order.move_to_end(key)
            self._stats.hits += 1
            return self._data[key]

    def put(self, key: K, value: V, ttl: Optional[float] = None) -> None:
        """Insert *key* with optional per-entry *ttl* override."""
        with self._lock:
            effective_ttl = ttl if ttl is not None else self._default_ttl
            self._data[key] = value
            self._expiry[key] = time.monotonic() + effective_ttl
            self._access_order[key] = None
            self._access_order.move_to_end(key)
            self._stats.puts += 1
            self._evict_if_needed()

    def evict(self, key: K) -> bool:
        with self._lock:
            if key in self._data:
                self._remove(key)
                return True
            return False

    def cleanup(self) -> int:
        """Remove all expired entries.  Returns count of removed entries."""
        with self._lock:
            now = time.monotonic()
            expired = [k for k, exp in self._expiry.items() if now > exp]
            for key in expired:
                self._remove(key)
            return len(expired)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._expiry.clear()
            self._access_order.clear()
            self._stats.reset()

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._data)

    @property
    def stats(self) -> CacheStats:
        with self._lock:
            self._stats.size = len(self._data)
            return self._stats

    def _remove(self, key: K) -> None:
        self._data.pop(key, None)
        self._expiry.pop(key, None)
        self._access_order.pop(key, None)
        self._stats.evictions += 1

    def _evict_if_needed(self) -> None:
        while len(self._data) > self._max_size:
            oldest_key, _ = self._access_order.popitem(last=False)
            self._remove(oldest_key)

    def __len__(self) -> int:
        return self.size

    def __contains__(self, key: K) -> bool:
        with self._lock:
            if key not in self._data:
                return False
            if time.monotonic() > self._expiry[key]:
                self._remove(key)
                return False
            return True

    def __repr__(self) -> str:
        return f"TTLCache(size={self.size}, default_ttl={self._default_ttl})"


# ---------------------------------------------------------------------------
# Disk Cache (file-system backed, pickle serialised)
# ---------------------------------------------------------------------------

class DiskCache:
    """Simple file-system backed cache using pickle serialization.

    Each entry is stored as a separate file under a root directory.
    Useful for caching large objects (vectors, model outputs) that
    should survive process restarts.

    Parameters
    ----------
    directory:
        Root directory for cache files.
    max_size_bytes:
        Maximum total cache size in bytes.  0 = unlimited.
    """

    def __init__(
        self,
        directory: str = ".cache",
        max_size_bytes: int = 0,
    ) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._max_size_bytes = max_size_bytes
        self._lock = threading.Lock()
        self._stats = CacheStats()

    def _key_path(self, key: str) -> Path:
        safe = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self._dir / f"{safe}.pkl"

    def get(self, key: str) -> Optional[Any]:
        """Retrieve cached value by *key*."""
        path = self._key_path(key)
        with self._lock:
            if not path.exists():
                self._stats.misses += 1
                return None
            try:
                with open(path, "rb") as fh:
                    data = pickle.load(fh)  # noqa: S301 – trusted internal cache
                self._stats.hits += 1
                return data
            except (pickle.UnpicklingError, EOFError, OSError) as exc:
                logger.warning("DiskCache read error for %s: %s", key, exc)
                self._stats.misses += 1
                return None

    def put(self, key: str, value: Any) -> None:
        """Store *value* under *key*."""
        path = self._key_path(key)
        with self._lock:
            try:
                with open(path, "wb") as fh:
                    pickle.dump(value, fh, protocol=pickle.HIGHEST_PROTOCOL)
                self._stats.puts += 1
                self._enforce_size_limit()
            except OSError as exc:
                logger.error("DiskCache write error for %s: %s", key, exc)

    def evict(self, key: str) -> bool:
        path = self._key_path(key)
        with self._lock:
            if path.exists():
                path.unlink()
                self._stats.evictions += 1
                return True
            return False

    def clear(self) -> None:
        with self._lock:
            for f in self._dir.glob("*.pkl"):
                f.unlink()
            self._stats.reset()

    def keys(self) -> list[str]:
        return [f.stem for f in self._dir.glob("*.pkl")]

    @property
    def size(self) -> int:
        with self._lock:
            return len(list(self._dir.glob("*.pkl")))

    @property
    def stats(self) -> CacheStats:
        self._stats.size = self.size
        return self._stats

    def _total_bytes(self) -> int:
        return sum(f.stat().st_size for f in self._dir.glob("*.pkl"))

    def _enforce_size_limit(self) -> None:
        if self._max_size_bytes <= 0:
            return
        while self._total_bytes() > self._max_size_bytes:
            oldest = None
            oldest_mtime = float("inf")
            for f in self._dir.glob("*.pkl"):
                mtime = f.stat().st_mtime
                if mtime < oldest_mtime:
                    oldest_mtime = mtime
                    oldest = f
            if oldest is None:
                break
            oldest.unlink()
            self._stats.evictions += 1

    def __repr__(self) -> str:
        return f"DiskCache(dir={self._dir!s}, size={self.size})"


# ---------------------------------------------------------------------------
# Cache-aside decorator (key-function based)
# ---------------------------------------------------------------------------

def cached(
    cache: Optional[Union[LRUCache, TTLCache]] = None,
    key_func: Optional[Callable[..., Hashable]] = None,
    ttl: Optional[float] = None,
) -> Callable:
    """Decorator that memoizes function results in a cache.

    Parameters
    ----------
    cache:
        An ``LRUCache`` or ``TTLCache`` instance.  If ``None``, a default
        ``LRUCache(max_size=256)`` is created.
    key_func:
        Function ``(args, kwargs) -> hashable_key``.  Defaults to
        ``(args, tuple(sorted(kwargs.items())))``.
    ttl:
        If provided and *cache* is a ``TTLCache``, override the default TTL.

    Examples
    --------
    >>> @cached(ttl=60.0)
    ... def fetch_user(user_id: int) -> dict:
    ...     return api.get(f"/users/{user_id}")
    """

    if cache is None:
        cache = LRUCache(max_size=256)

    def _default_key(args: tuple, kwargs: dict) -> Hashable:
        return (args, tuple(sorted(kwargs.items())))

    _key_fn = key_func or _default_key

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            ck = _key_fn(args, kwargs)
            result = cache.get(ck)
            if result is not None:
                return result
            result = fn(*args, **kwargs)
            if isinstance(cache, TTLCache):
                cache.put(ck, result, ttl=ttl)
            else:
                cache.put(ck, result)
            return result

        wrapper.cache = cache  # type: ignore[attr-defined]
        wrapper.cache_clear = lambda: cache.clear()  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# TTL cache decorator (convenience)
# ---------------------------------------------------------------------------

def ttl_cache(
    ttl: float = 300.0,
    maxsize: int = 256,
) -> Callable:
    """Decorator that caches results with a time-to-live.

    Each call creates or reuses a ``TTLCache`` bound to the function.

    Examples
    --------
    >>> @ttl_cache(ttl=60.0)
    ... def get_config(path: str) -> dict:
    ...     return json.load(open(path))
    """
    _cache = TTLCache(max_size=maxsize, default_ttl=ttl)

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = (args, tuple(sorted(kwargs.items())))
            result = _cache.get(key)
            if result is not None:
                return result
            result = fn(*args, **kwargs)
            _cache.put(key, result)
            return result

        wrapper.cache = _cache  # type: ignore[attr-defined]
        wrapper.cache_clear = lambda: _cache.clear()  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# LRU cache decorator (convenience, mimics functools.lru_cache interface)
# ---------------------------------------------------------------------------

def lru_cache_result(maxsize: int = 128) -> Callable:
    """Decorator that caches results in an LRU cache.

    Provides a ``cache_clear()`` method and ``cache_info()`` property.

    Examples
    --------
    >>> @lru_cache_result(maxsize=64)
    ... def expensive_computation(n: int) -> int:
    ...     return sum(i ** 2 for i in range(n))
    """
    _cache: LRUCache = LRUCache(max_size=maxsize)

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = (args, tuple(sorted(kwargs.items())))
            result = _cache.get(key)
            if result is not None:
                return result
            result = fn(*args, **kwargs)
            _cache.put(key, result)
            return result

        def cache_clear() -> None:
            _cache.clear()

        def cache_info() -> Dict[str, Any]:
            return _cache.stats.to_dict()

        wrapper.cache_clear = cache_clear  # type: ignore[attr-defined]
        wrapper.cache_info = cache_info  # type: ignore[attr-defined]
        wrapper.cache = _cache  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# Auto-cleanup background helper
# ---------------------------------------------------------------------------

class CacheCleanup:
    """Periodically runs ``cleanup()`` on TTL caches in a background thread.

    Usage::

        cleanup = CacheCleanup(interval=60.0)
        cleanup.register(my_ttl_cache)
        cleanup.start()
        # ... later ...
        cleanup.stop()
    """

    def __init__(self, interval: float = 60.0) -> None:
        self._interval = interval
        self._caches: list[TTLCache] = []
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def register(self, cache: TTLCache) -> None:
        self._caches.append(cache)

    def unregister(self, cache: TTLCache) -> None:
        self._caches = [c for c in self._caches if c is not cache]

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=self._interval + 1)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=self._interval)
            if self._stop_event.is_set():
                break
            total_cleaned = 0
            for c in self._caches:
                total_cleaned += c.cleanup()
            if total_cleaned > 0:
                logger.debug("CacheCleanup: removed %d expired entries", total_cleaned)


# ---------------------------------------------------------------------------
# Convenience factory
# ---------------------------------------------------------------------------

def create_cache(
    kind: str = "lru",
    max_size: int = 128,
    default_ttl: float = 300.0,
    directory: str = ".cache",
) -> Union[LRUCache, TTLCache, DiskCache]:
    """Factory that returns a cache by name.

    Parameters
    ----------
    kind:
        One of ``"lru"``, ``"ttl"``, ``"disk"``.
    max_size:
        Max entries for LRU/TTL caches.
    default_ttl:
        Default TTL in seconds for TTL cache.
    directory:
        Root directory for disk cache.

    Returns
    -------
    LRUCache | TTLCache | DiskCache
    """
    if kind == "lru":
        return LRUCache(max_size=max_size)
    if kind == "ttl":
        return TTLCache(max_size=max_size, default_ttl=default_ttl)
    if kind == "disk":
        return DiskCache(directory=directory)
    raise ValueError(f"Unknown cache kind: {kind!r}")


# ---------------------------------------------------------------------------
# Cache statistics aggregator
# ---------------------------------------------------------------------------

class CacheStatsAggregator:
    """Aggregate statistics across multiple cache instances."""

    def __init__(self) -> None:
        self._caches: Dict[str, Union[LRUCache, TTLCache, DiskCache]] = {}

    def register(self, name: str, cache: Union[LRUCache, TTLCache, DiskCache]) -> None:
        self._caches[name] = cache

    def unregister(self, name: str) -> None:
        self._caches.pop(name, None)

    def summary(self) -> Dict[str, Dict[str, Any]]:
        """Return per-cache stats and aggregate totals."""
        result: Dict[str, Any] = {"total": {"hits": 0, "misses": 0, "evictions": 0}}
        for name, cache in self._caches.items():
            s = cache.stats.to_dict()
            result[name] = s
            result["total"]["hits"] += s["hits"]
            result["total"]["misses"] += s["misses"]
            result["total"]["evictions"] += s["evictions"]
        total = result["total"]
        total_requests = total["hits"] + total["misses"]
        total["hit_rate"] = (
            round(total["hits"] / total_requests, 4) if total_requests > 0 else 0.0
        )
        return result

    def reset_all(self) -> None:
        for cache in self._caches.values():
            cache.clear()

    def clear_all(self) -> None:
        self.reset_all()
        self._caches.clear()
