"""Response cache for the Multi-Agent Engineering System.

Provides exact-match cache (hash-based), semantic cache (similarity-based),
cache invalidation (TTL and LRU), and cache statistics.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, Generic, List, Optional, Tuple, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class InvalidationPolicy(Enum):
    """Cache invalidation strategies."""

    TTL = "ttl"
    LRU = "lru"
    TTL_AND_LRU = "ttl_and_lru"
    MANUAL = "manual"


@dataclass
class CacheEntry(Generic[T]):
    """Single cache entry with metadata."""

    key: str
    value: T
    created_at: float = field(default_factory=time.monotonic)
    last_accessed: float = field(default_factory=time.monotonic)
    access_count: int = 0
    ttl_seconds: Optional[float] = None
    token_count: int = 0
    model: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def age_seconds(self) -> float:
        return time.monotonic() - self.created_at

    @property
    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_accessed

    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        return self.age_seconds > self.ttl_seconds

    def touch(self) -> None:
        self.last_accessed = time.monotonic()
        self.access_count += 1


@dataclass
class CacheStats:
    """Aggregate cache statistics."""

    total_entries: int = 0
    total_hits: int = 0
    total_misses: int = 0
    total_evictions: int = 0
    total_sets: int = 0
    total_gets: int = 0
    total_size_bytes: int = 0
    avg_access_count: float = 0.0
    oldest_entry_age: float = 0.0
    newest_entry_age: float = 0.0

    @property
    def hit_rate(self) -> float:
        total = self.total_hits + self.total_misses
        return self.total_hits / total if total > 0 else 0.0

    @property
    def miss_rate(self) -> float:
        return 1.0 - self.hit_rate


@dataclass
class SemanticSimilarity:
    """Result of a semantic similarity lookup."""

    key: str
    value: Any
    score: float
    token_count: int = 0
    model: str = ""


class ExactMatchCache:
    """Hash-based exact-match cache with LRU eviction and TTL support.

    Thread-safe: all operations are protected by a reentrant lock.
    """

    def __init__(
        self,
        max_size: int = 1024,
        default_ttl: Optional[float] = 3600.0,
        invalidation_policy: InvalidationPolicy = InvalidationPolicy.TTL_AND_LRU,
    ) -> None:
        self._max_size = max_size
        self._default_ttl = default_ttl
        self._policy = invalidation_policy
        self._cache: OrderedDict[str, CacheEntry[Any]] = OrderedDict()
        self._lock = threading.RLock()
        self._stats = CacheStats()
        logger.info(
            "ExactMatchCache initialized (max=%d, ttl=%s, policy=%s)",
            self._max_size,
            self._default_ttl,
            self._policy.value,
        )

    # ---- Core API ----

    def get(
        self,
        key: str,
        default: Any = None,
    ) -> Any:
        """Retrieve a cached value by exact key.

        Returns *default* on miss or expiry.
        """
        with self._lock:
            self._stats.total_gets += 1
            entry = self._cache.get(key)
            if entry is None:
                self._stats.total_misses += 1
                return default
            if entry.is_expired():
                self._remove_entry(key)
                self._stats.total_misses += 1
                logger.debug("Cache expired: key=%s", key)
                return default
            entry.touch()
            self._cache.move_to_end(key)
            self._stats.total_hits += 1
            logger.debug("Cache hit: key=%s (access_count=%d)", key, entry.access_count)
            return entry.value

    def set(
        self,
        key: str,
        value: Any,
        ttl: Optional[float] = None,
        token_count: int = 0,
        model: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Store a value in the cache under *key*."""
        ttl = ttl if ttl is not None else self._default_ttl
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                existing = self._cache[key]
                existing.value = value
                existing.ttl_seconds = ttl
                existing.token_count = token_count
                existing.model = model
                if metadata:
                    existing.metadata.update(metadata)
                existing.touch()
            else:
                self._cache[key] = CacheEntry(
                    key=key,
                    value=value,
                    ttl_seconds=ttl,
                    token_count=token_count,
                    model=model,
                    metadata=metadata or {},
                )
            self._stats.total_sets += 1
            self._evict_if_needed()
        logger.debug("Cache set: key=%s (size=%d)", key, len(self._cache))

    def has(self, key: str) -> bool:
        """Check whether *key* exists and is not expired."""
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return False
            if entry.is_expired():
                self._remove_entry(key)
                return False
            return True

    def delete(self, key: str) -> bool:
        """Remove *key* from the cache. Returns True if it existed."""
        with self._lock:
            if key in self._cache:
                self._remove_entry(key)
                return True
            return False

    def peek(self, key: str, default: Any = None) -> Any:
        """Like *get* but does not update access time (no LRU promotion)."""
        with self._lock:
            entry = self._cache.get(key)
            if entry is None or entry.is_expired():
                return default
            return entry.value

    def clear(self) -> int:
        """Remove all entries. Returns count removed."""
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            self._stats.total_evictions += count
            return count

    def size(self) -> int:
        """Number of live (non-expired) entries."""
        with self._lock:
            self._evict_expired()
            return len(self._cache)

    def keys(self) -> List[str]:
        """List all live keys."""
        with self._lock:
            self._evict_expired()
            return list(self._cache.keys())

    def get_or_set(
        self,
        key: str,
        factory: Callable[[], Any],
        ttl: Optional[float] = None,
        token_count: int = 0,
        model: str = "",
    ) -> Any:
        """Retrieve from cache or compute via *factory* and store the result."""
        value = self.get(key)
        if value is not None:
            return value
        value = factory()
        self.set(
            key, value, ttl=ttl, token_count=token_count, model=model
        )
        return value

    def invalidate_by_prefix(self, prefix: str) -> int:
        """Remove all entries whose key starts with *prefix*."""
        with self._lock:
            keys_to_remove = [k for k in self._cache if k.startswith(prefix)]
            for key in keys_to_remove:
                self._remove_entry(key)
            return len(keys_to_remove)

    def invalidate_by_model(self, model: str) -> int:
        """Remove all entries associated with *model*."""
        with self._lock:
            keys_to_remove = [
                k for k, e in self._cache.items() if e.model == model
            ]
            for key in keys_to_remove:
                self._remove_entry(key)
            return len(keys_to_remove)

    # ---- Stats ----

    def get_stats(self) -> CacheStats:
        """Return aggregate cache statistics."""
        with self._lock:
            self._evict_expired()
            stats = CacheStats(
                total_entries=len(self._cache),
                total_hits=self._stats.total_hits,
                total_misses=self._stats.total_misses,
                total_evictions=self._stats.total_evictions,
                total_sets=self._stats.total_sets,
                total_gets=self._stats.total_gets,
            )
            if self._cache:
                ages = [e.age_seconds for e in self._cache.values()]
                access_counts = [e.access_count for e in self._cache.values()]
                stats.oldest_entry_age = max(ages)
                stats.newest_entry_age = min(ages)
                stats.avg_access_count = sum(access_counts) / len(access_counts)
            return stats

    # ---- Internal ----

    def _remove_entry(self, key: str) -> None:
        if key in self._cache:
            del self._cache[key]
            self._stats.total_evictions += 1

    def _evict_if_needed(self) -> None:
        while len(self._cache) > self._max_size:
            if self._policy in (InvalidationPolicy.LRU, InvalidationPolicy.TTL_AND_LRU):
                self._cache.popitem(last=False)
                self._stats.total_evictions += 1
            else:
                break

    def _evict_expired(self) -> None:
        expired_keys = [
            k for k, e in self._cache.items() if e.is_expired()
        ]
        for key in expired_keys:
            self._remove_entry(key)


class SemanticCache:
    """Similarity-based cache that matches near-duplicate queries.

    Uses a simple embedding-free approach: character n-gram Jaccard
    similarity. For production use with high accuracy requirements,
    replace _similarity() with a real embedding-based scorer.
    """

    def __init__(
        self,
        max_size: int = 512,
        similarity_threshold: float = 0.85,
        default_ttl: Optional[float] = 7200.0,
        ngram_size: int = 3,
    ) -> None:
        self._max_size = max_size
        self._similarity_threshold = similarity_threshold
        self._default_ttl = default_ttl
        self._ngram_size = ngram_size
        self._cache: OrderedDict[str, CacheEntry[Any]] = OrderedDict()
        self._ngram_index: Dict[str, set[str]] = {}
        self._lock = threading.RLock()
        self._stats = CacheStats()
        logger.info(
            "SemanticCache initialized (max=%d, threshold=%.2f, ngram=%d)",
            self._max_size,
            self._similarity_threshold,
            self._ngram_size,
        )

    def get(
        self,
        query: str,
        default: Any = None,
    ) -> Optional[SemanticSimilarity]:
        """Find the most similar cached entry to *query*."""
        with self._lock:
            self._stats.total_gets += 1
            query_ngrams = self._compute_ngrams(query)
            candidates = set()
            for ng in query_ngrams:
                candidates.update(self._ngram_index.get(ng, set()))

            best_key: Optional[str] = None
            best_score = 0.0
            for key in candidates:
                entry = self._cache.get(key)
                if entry is None or entry.is_expired():
                    continue
                entry_text = entry.metadata.get("original_text", key)
                score = self._similarity(query, entry_text)
                if score > best_score:
                    best_score = score
                    best_key = key

            if best_key is not None and best_score >= self._similarity_threshold:
                entry = self._cache[best_key]
                entry.touch()
                self._cache.move_to_end(best_key)
                self._stats.total_hits += 1
                logger.debug(
                    "Semantic cache hit: query_len=%d score=%.3f",
                    len(query),
                    best_score,
                )
                return SemanticSimilarity(
                    key=best_key,
                    value=entry.value,
                    score=best_score,
                    token_count=entry.token_count,
                    model=entry.model,
                )
            self._stats.total_misses += 1
            return None

    def set(
        self,
        key: str,
        value: Any,
        text: Optional[str] = None,
        ttl: Optional[float] = None,
        token_count: int = 0,
        model: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Store a value with optional original text for similarity matching."""
        ttl = ttl if ttl is not None else self._default_ttl
        text = text or key
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                existing = self._cache[key]
                existing.value = value
                existing.ttl_seconds = ttl
                existing.touch()
            else:
                meta = dict(metadata or {})
                meta["original_text"] = text
                self._cache[key] = CacheEntry(
                    key=key,
                    value=value,
                    ttl_seconds=ttl,
                    token_count=token_count,
                    model=model,
                    metadata=meta,
                )
                ngrams = self._compute_ngrams(text)
                for ng in ngrams:
                    self._ngram_index.setdefault(ng, set()).add(key)
            self._stats.total_sets += 1
            self._evict_if_needed()
        logger.debug("Semantic cache set: key=%s", key)

    def delete(self, key: str) -> bool:
        with self._lock:
            if key in self._cache:
                entry = self._cache.pop(key)
                text = entry.metadata.get("original_text", key)
                for ng in self._compute_ngrams(text):
                    bucket = self._ngram_index.get(ng)
                    if bucket:
                        bucket.discard(key)
                        if not bucket:
                            del self._ngram_index[ng]
                self._stats.total_evictions += 1
                return True
            return False

    def clear(self) -> int:
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            self._ngram_index.clear()
            self._stats.total_evictions += count
            return count

    def size(self) -> int:
        with self._lock:
            self._evict_expired()
            return len(self._cache)

    def get_stats(self) -> CacheStats:
        with self._lock:
            self._evict_expired()
            return CacheStats(
                total_entries=len(self._cache),
                total_hits=self._stats.total_hits,
                total_misses=self._stats.total_misses,
                total_evictions=self._stats.total_evictions,
                total_sets=self._stats.total_sets,
                total_gets=self._stats.total_gets,
            )

    # ---- Similarity ----

    @staticmethod
    def _similarity(a: str, b: str) -> float:
        """Jaccard similarity over character n-grams."""
        if not a or not b:
            return 0.0
        if a == b:
            return 1.0
        ngram_size = 3
        a_ngrams = set()
        b_ngrams = set()
        a_lower = a.lower()
        b_lower = b.lower()
        for i in range(max(0, len(a_lower) - ngram_size + 1)):
            a_ngrams.add(a_lower[i : i + ngram_size])
        for i in range(max(0, len(b_lower) - ngram_size + 1)):
            b_ngrams.add(b_lower[i : i + ngram_size])
        if not a_ngrams or not b_ngrams:
            return 0.0
        intersection = a_ngrams & b_ngrams
        union = a_ngrams | b_ngrams
        return len(intersection) / len(union) if union else 0.0

    def _compute_ngrams(self, text: str) -> set[str]:
        """Compute word-level n-grams for index lookup."""
        words = text.lower().split()
        if not words:
            return set()
        n = min(2, len(words))
        result: set[str] = set()
        for i in range(len(words) - n + 1):
            ng = " ".join(words[i : i + n])
            result.add(ng)
        return result

    def _evict_if_needed(self) -> None:
        while len(self._cache) > self._max_size:
            evicted_key, _ = self._cache.popitem(last=False)
            self._stats.total_evictions += 1
            self._rebuild_ngram_index()

    def _evict_expired(self) -> None:
        expired = [k for k, e in self._cache.items() if e.is_expired()]
        for key in expired:
            self.delete(key)

    def _rebuild_ngram_index(self) -> None:
        self._ngram_index.clear()
        for key, entry in self._cache.items():
            text = entry.metadata.get("original_text", key)
            for ng in self._compute_ngrams(text):
                self._ngram_index.setdefault(ng, set()).add(key)


class ResponseCache:
    """Unified response cache combining exact-match and semantic lookup.

    Lookup order: exact match -> semantic match -> miss.
    On miss, the caller can store the result which populates both layers.
    """

    def __init__(
        self,
        exact_max_size: int = 1024,
        semantic_max_size: int = 512,
        semantic_threshold: float = 0.85,
        default_ttl: Optional[float] = 3600.0,
        invalidation_policy: InvalidationPolicy = InvalidationPolicy.TTL_AND_LRU,
    ) -> None:
        self._exact = ExactMatchCache(
            max_size=exact_max_size,
            default_ttl=default_ttl,
            invalidation_policy=invalidation_policy,
        )
        self._semantic = SemanticCache(
            max_size=semantic_max_size,
            similarity_threshold=semantic_threshold,
            default_ttl=default_ttl,
        )
        self._lock = threading.RLock()
        logger.info(
            "ResponseCache initialized (exact=%d, semantic=%d)",
            exact_max_size,
            semantic_max_size,
        )

    def get(
        self,
        key: str,
        text: Optional[str] = None,
        default: Any = None,
    ) -> Any:
        """Look up *key* in exact cache, then semantic cache."""
        result = self._exact.get(key)
        if result is not None:
            logger.debug("ResponseCache exact hit: %s", key)
            return result
        if text:
            semantic_result = self._semantic.get(text)
            if semantic_result is not None:
                logger.debug(
                    "ResponseCache semantic hit: score=%.3f", semantic_result.score
                )
                self._exact.set(
                    key,
                    semantic_result.value,
                    token_count=semantic_result.token_count,
                    model=semantic_result.model,
                )
                return semantic_result.value
        logger.debug("ResponseCache miss: %s", key)
        return default

    def set(
        self,
        key: str,
        value: Any,
        text: Optional[str] = None,
        ttl: Optional[float] = None,
        token_count: int = 0,
        model: str = "",
    ) -> None:
        """Store a response in both exact and semantic caches."""
        with self._lock:
            self._exact.set(
                key, value, ttl=ttl, token_count=token_count, model=model
            )
            self._semantic.set(
                key, value, text=text, ttl=ttl, token_count=token_count, model=model
            )

    def invalidate(self, key: str) -> bool:
        """Remove from both caches."""
        with self._lock:
            exact_removed = self._exact.delete(key)
            semantic_removed = self._semantic.delete(key)
            return exact_removed or semantic_removed

    def invalidate_by_model(self, model: str) -> int:
        """Remove all entries for a model from both caches."""
        with self._lock:
            exact_count = self._exact.invalidate_by_model(model)
            return exact_count

    def clear(self) -> int:
        """Clear both caches."""
        with self._lock:
            exact_count = self._exact.clear()
            self._semantic.clear()
            return exact_count

    def get_stats(self) -> Dict[str, CacheStats]:
        """Return stats from both cache layers."""
        return {
            "exact": self._exact.get_stats(),
            "semantic": self._semantic.get_stats(),
        }

    def combined_hit_rate(self) -> float:
        """Overall hit rate across both layers."""
        exact_stats = self._exact.get_stats()
        total_gets = exact_stats.total_gets
        total_hits = exact_stats.total_hits
        semantic_stats = self._semantic.get_stats()
        total_gets += semantic_stats.total_gets
        total_hits += semantic_stats.total_hits
        return total_hits / total_gets if total_gets > 0 else 0.0

    def make_key(
        self,
        model: str,
        prompt: str,
        system: Optional[str] = None,
        temperature: float = 0.0,
    ) -> str:
        """Generate a deterministic cache key from request parameters."""
        parts = [model, prompt]
        if system:
            parts.append(system)
        parts.append(f"t={temperature:.2f}")
        combined = "|".join(parts)
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:32]


def create_response_cache(
    max_size: int = 1024,
    ttl: float = 3600.0,
    semantic_threshold: float = 0.85,
) -> ResponseCache:
    """Factory for creating a configured ResponseCache."""
    return ResponseCache(
        exact_max_size=max_size,
        semantic_max_size=max_size // 2,
        semantic_threshold=semantic_threshold,
        default_ttl=ttl,
    )
