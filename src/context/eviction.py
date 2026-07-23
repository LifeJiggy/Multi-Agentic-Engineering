"""
Context Eviction Policies for Multi-Agent Engineering System.

Implements LRU, LFU, priority-based, summary-based, and token-aware eviction
strategies for managing context window overflow.
"""

from __future__ import annotations

import heapq
import logging
import time
from collections import defaultdict, OrderedDict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class EvictionStrategy(Enum):
    """Available eviction strategies."""
    LRU = auto()
    LFU = auto()
    PRIORITY_BASED = auto()
    SUMMARY_BASED = auto()
    TOKEN_AWARE = auto()
    HYBRID = auto()
    AGE_BASED = auto()
    COST_BASED = auto()


class EvictionReason(Enum):
    """Why an item was evicted."""
    LRU_EXPIRY = auto()
    LOW_FREQUENCY = auto()
    LOW_PRIORITY = auto()
    SUMMARY_CREATED = auto()
    TOKEN_BUDGET = auto()
    AGE_EXPIRY = auto()
    COST_EXCEEDED = auto()
    MANUAL = auto()


@dataclass
class EvictableItem:
    """An item that can be evicted from the context window."""
    item_id: str
    content: str
    token_count: int
    priority: float = 5.0
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    source_type: str = "unknown"
    metadata: Dict[str, Any] = field(default_factory=dict)
    pinned: bool = False
    evictable: bool = True
    summary: str = ""
    cost: float = 1.0
    relevance_score: float = 0.5

    def access(self) -> None:
        self.last_accessed = time.time()
        self.access_count += 1

    def age_seconds(self) -> float:
        return time.time() - self.created_at

    def idle_seconds(self) -> float:
        return time.time() - self.last_accessed

    def eviction_score(self) -> float:
        age_penalty = min(self.age_seconds() / 3600.0, 10.0) * 0.3
        idle_penalty = min(self.idle_seconds() / 600.0, 10.0) * 0.2
        freq_bonus = min(self.access_count, 20) * 0.05
        return self.priority + age_penalty + idle_penalty - freq_bonus


@dataclass
class EvictionResult:
    """Result of an eviction operation."""
    evicted: List[EvictableItem]
    retained: List[EvictableItem]
    tokens_freed: int
    strategy_used: EvictionStrategy
    reason: EvictionReason
    summary: str = ""
    total_items_before: int = 0
    total_items_after: int = 0
    eviction_time_ms: float = 0.0


@dataclass
class EvictionPolicy:
    """Configuration for an eviction policy."""
    strategy: EvictionStrategy
    target_reduction_pct: float = 0.3
    max_item_age_seconds: float = 3600.0
    min_retention_count: int = 5
    min_retention_tokens: int = 1000
    summary_threshold: int = 3
    token_budget: int = 8192
    preserve_pinned: bool = True
    preserve_recent_count: int = 3


class LRUCache:
    """Least Recently Used eviction cache."""

    def __init__(self, max_size: int = 100) -> None:
        self._max_size = max_size
        self._items: OrderedDict[str, EvictableItem] = OrderedDict()

    def get(self, item_id: str) -> EvictableItem | None:
        if item_id in self._items:
            self._items.move_to_end(item_id)
            self._items[item_id].access()
            return self._items[item_id]
        return None

    def put(self, item: EvictableItem) -> None:
        if item.item_id in self._items:
            self._items.move_to_end(item.item_id)
            self._items[item.item_id] = item
        else:
            if len(self._items) >= self._max_size:
                self._items.popitem(last=False)
            self._items[item.item_id] = item

    def evict_oldest(self) -> EvictableItem | None:
        if self._items:
            item_id, item = self._items.popitem(last=False)
            return item
        return None

    def evict_lru(self, count: int = 1) -> List[EvictableItem]:
        evicted: List[EvictableItem] = []
        for _ in range(min(count, len(self._items))):
            item = self.evict_oldest()
            if item:
                evicted.append(item)
        return evicted

    def remove(self, item_id: str) -> bool:
        if item_id in self._items:
            del self._items[item_id]
            return True
        return False

    def items(self) -> List[EvictableItem]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def total_tokens(self) -> int:
        return sum(item.token_count for item in self._items.values())


class LFUCache:
    """Least Frequently Used eviction cache."""

    def __init__(self, max_size: int = 100) -> None:
        self._max_size = max_size
        self._items: Dict[str, EvictableItem] = {}
        self._freq_heap: List[Tuple[int, float, str]] = []
        self._counter: int = 0

    def get(self, item_id: str) -> EvictableItem | None:
        if item_id in self._items:
            item = self._items[item_id]
            item.access()
            self._counter += 1
            heapq.heappush(
                self._freq_heap, (item.access_count, self._counter, item_id)
            )
            return item
        return None

    def put(self, item: EvictableItem) -> None:
        if item.item_id in self._items:
            self._items[item.item_id] = item
            self._counter += 1
            heapq.heappush(
                self._freq_heap, (item.access_count, self._counter, item.item_id)
            )
        else:
            if len(self._items) >= self._max_size:
                self._evict_min_freq()
            self._items[item.item_id] = item
            self._counter += 1
            heapq.heappush(
                self._freq_heap, (item.access_count, self._counter, item.item_id)
            )

    def _evict_min_freq(self) -> None:
        while self._freq_heap:
            freq, _, item_id = heapq.heappop(self._freq_heap)
            if item_id in self._items and self._items[item_id].access_count == freq:
                del self._items[item_id]
                return

    def evict_least_frequent(self, count: int = 1) -> List[EvictableItem]:
        evicted: List[EvictableItem] = []
        for _ in range(min(count, len(self._items))):
            self._evict_min_freq()
        return evicted

    def items(self) -> List[EvictableItem]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def total_tokens(self) -> int:
        return sum(item.token_count for item in self._items.values())


class SummaryEvictionManager:
    """Evicts items by creating summaries of evicted content."""

    def __init__(self, summarizer: Callable[[List[str]], str] | None = None) -> None:
        self._summarizer = summarizer or self._default_summarizer
        self._summaries: Dict[str, str] = {}
        self._evicted_contents: Dict[str, List[str]] = {}

    @staticmethod
    def _default_summarizer(texts: List[str]) -> str:
        if not texts:
            return ""
        key_points: List[str] = []
        for text in texts:
            sentences = [s.strip() for s in text.replace("\n", " ").split(".") if s.strip()]
            if sentences:
                key_points.append(sentences[0] + ".")
            if len(sentences) > 2:
                key_points.append(sentences[-1] + ".")
        return " ".join(key_points)

    def create_summary(
        self, items: List[EvictableItem], group_key: str = "default"
    ) -> str:
        texts = [item.content for item in items]
        summary = self._summarizer(texts)
        self._summaries[group_key] = summary
        self._evicted_contents[group_key] = texts
        logger.info(
            "Created summary for group '%s': %d items → %d chars",
            group_key,
            len(items),
            len(summary),
        )
        return summary

    def get_summary(self, group_key: str) -> str:
        return self._summaries.get(group_key, "")

    def evict_with_summary(
        self,
        items: List[EvictableItem],
        tokens_to_free: int,
        preserve_pinned: bool = True,
    ) -> Tuple[List[EvictableItem], str]:
        candidates = [
            i for i in items
            if (not preserve_pinned or not i.pinned) and i.evictable
        ]
        candidates.sort(key=lambda i: i.eviction_score())

        evicted: List[EvictableItem] = []
        tokens_freed = 0
        for item in candidates:
            if tokens_freed >= tokens_to_free:
                break
            evicted.append(item)
            tokens_freed += item.token_count

        remaining = [i for i in items if i not in evicted]
        summary = ""
        if evicted:
            summary = self.create_summary(evicted, f"group_{int(time.time())}")
            summary_item = EvictableItem(
                item_id=f"summary_{int(time.time())}",
                content=summary,
                token_count=len(summary) // 4,
                priority=6.0,
                source_type="summary",
                metadata={"evicted_ids": [e.item_id for e in evicted]},
            )
            remaining.append(summary_item)

        return remaining, summary


class TokenAwareEvictor:
    """Evicts items to meet a token budget, considering item value."""

    def __init__(self) -> None:
        self._cost_weights: Dict[str, float] = {
            "system": 10.0,
            "query": 8.0,
            "instruction": 7.0,
            "memory": 5.0,
            "document": 4.0,
            "history": 3.0,
            "tool": 2.0,
            "unknown": 1.0,
        }

    def evict_to_budget(
        self,
        items: List[EvictableItem],
        budget_tokens: int,
        preserve_pinned: bool = True,
    ) -> Tuple[List[EvictableItem], List[EvictableItem]]:
        total_tokens = sum(i.token_count for i in items)
        if total_tokens <= budget_tokens:
            return items, []

        tokens_to_free = total_tokens - budget_tokens
        candidates = [
            i for i in items
            if (not preserve_pinned or not i.pinned) and i.evictable
        ]

        scored: List[Tuple[float, EvictableItem]] = []
        for item in candidates:
            cost_weight = self._cost_weights.get(item.source_type, 1.0)
            value = item.priority * cost_weight * item.relevance_score
            score = value - item.eviction_score()
            scored.append((score, item))

        scored.sort(key=lambda x: x[0])

        evicted: List[EvictableItem] = []
        freed = 0
        for score, item in scored:
            if freed >= tokens_to_free:
                break
            evicted.append(item)
            freed += item.token_count

        retained = [i for i in items if i not in evicted]
        return retained, evicted

    def estimate_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)


class HybridEvictor:
    """Combines multiple eviction strategies for optimal results."""

    def __init__(self, policy: EvictionPolicy | None = None) -> None:
        self._policy = policy or EvictionPolicy(strategy=EvictionStrategy.HYBRID)
        self._lru = LRUCache(max_size=200)
        self._lfu = LFUCache(max_size=200)
        self._summary_mgr = SummaryEvictionManager()
        self._token_evictor = TokenAwareEvictor()
        self._eviction_log: List[Dict[str, Any]] = []

    def register_items(self, items: List[EvictableItem]) -> None:
        for item in items:
            self._lru.put(item)
            self._lfu.put(item)

    def hybrid_evict(
        self, items: List[EvictableItem], tokens_to_free: int
    ) -> EvictionResult:
        start = time.time()
        evicted: List[EvictableItem] = []

        # Phase 1: Age-based eviction
        age_threshold = self._policy.max_item_age_seconds
        age_evicted = [
            i for i in items
            if i.age_seconds() > age_threshold and not i.pinned and i.evictable
        ]
        evicted.extend(age_evicted)
        freed_age = sum(i.token_count for i in age_evicted)

        # Phase 2: Token-aware eviction for remaining budget
        remaining_items = [i for i in items if i not in evicted]
        tokens_still_needed = tokens_to_free - freed_age
        if tokens_still_needed > 0:
            token_retained, token_evicted = self._token_evictor.evict_to_budget(
                remaining_items, sum(i.token_count for i in remaining_items) - tokens_still_needed,
                preserve_pinned=self._policy.preserve_pinned,
            )
            evicted.extend(token_evicted)

        # Phase 3: Summary creation for large eviction sets
        summary = ""
        if len(evicted) >= self._policy.summary_threshold:
            summary = self._summary_mgr.create_summary(evicted, f"hybrid_{int(time.time())}")

        total_freed = sum(i.token_count for i in evicted)
        retained = [i for i in items if i not in evicted]
        elapsed = (time.time() - start) * 1000

        result = EvictionResult(
            evicted=evicted,
            retained=retained,
            tokens_freed=total_freed,
            strategy_used=EvictionStrategy.HYBRID,
            reason=EvictionReason.TOKEN_BUDGET,
            summary=summary,
            total_items_before=len(items),
            total_items_after=len(retained),
            eviction_time_ms=elapsed,
        )

        self._eviction_log.append({
            "timestamp": time.time(),
            "items_evicted": len(evicted),
            "tokens_freed": total_freed,
        })

        logger.info(
            "Hybrid eviction: %d items evicted, %d tokens freed, %.1fms",
            len(evicted),
            total_freed,
            elapsed,
        )
        return result

    def get_summary(self, group_key: str = "default") -> str:
        return self._summary_mgr.get_summary(group_key)


class EvictionPolicies:
    """
    Manages and applies context eviction policies.

    Provides a unified interface for all eviction strategies with
    configurable policies and automatic strategy selection.
    """

    def __init__(self, policy: EvictionPolicy | None = None) -> None:
        self._policy = policy or EvictionPolicy(strategy=EvictionStrategy.HYBRID)
        self._hybrid = HybridEvictor(self._policy)
        self._items: List[EvictableItem] = []
        self._eviction_history: List[EvictionResult] = []
        self._total_evicted = 0
        self._total_freed = 0
        logger.info(
            "EvictionPolicies initialized: strategy=%s",
            self._policy.strategy.name,
        )

    @property
    def policy(self) -> EvictionPolicy:
        return self._policy

    @policy.setter
    def policy(self, value: EvictionPolicy) -> None:
        self._policy = value
        self._hybrid = HybridEvictor(value)

    @property
    def items(self) -> List[EvictableItem]:
        return list(self._items)

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_items": len(self._items),
            "total_tokens": sum(i.token_count for i in self._items),
            "total_evictions": self._total_evicted,
            "total_tokens_freed": self._total_freed,
            "strategy": self._policy.strategy.name,
        }

    def add_item(self, item: EvictableItem) -> None:
        self._items.append(item)
        self._hybrid.register_items([item])

    def add_items(self, items: List[EvictableItem]) -> None:
        self._items.extend(items)
        self._hybrid.register_items(items)

    def remove_item(self, item_id: str) -> bool:
        for idx, item in enumerate(self._items):
            if item.item_id == item_id:
                self._items.pop(idx)
                return True
        return False

    def get_item(self, item_id: str) -> EvictableItem | None:
        for item in self._items:
            if item.item_id == item_id:
                item.access()
                return item
        return None

    def total_tokens(self) -> int:
        return sum(i.token_count for i in self._items)

    def needs_eviction(self) -> bool:
        return self.total_tokens() > self._policy.token_budget

    def tokens_over_budget(self) -> int:
        return max(0, self.total_tokens() - self._policy.token_budget)

    def evict(self) -> EvictionResult:
        tokens_to_free = self.tokens_over_budget()
        if tokens_to_free <= 0:
            return EvictionResult(
                evicted=[],
                retained=list(self._items),
                tokens_freed=0,
                strategy_used=self._policy.strategy,
                reason=EvictionReason.TOKEN_BUDGET,
                total_items_before=len(self._items),
                total_items_after=len(self._items),
            )

        result = self._hybrid.hybrid_evict(self._items, tokens_to_free)

        self._items = result.retained
        self._eviction_history.append(result)
        self._total_evicted += len(result.evicted)
        self._total_freed += result.tokens_freed

        return result

    def evict_by_strategy(
        self, strategy: EvictionStrategy, tokens_to_free: int | None = None
    ) -> EvictionResult:
        target_tokens = tokens_to_free or self.tokens_over_budget()

        if strategy == EvictionStrategy.LRU:
            return self._evict_lru(target_tokens)
        elif strategy == EvictionStrategy.LFU:
            return self._evict_lfu(target_tokens)
        elif strategy == EvictionStrategy.PRIORITY_BASED:
            return self._evict_priority(target_tokens)
        elif strategy == EvictionStrategy.AGE_BASED:
            return self._evict_age(target_tokens)
        else:
            return self.evict()

    def _evict_lru(self, tokens_to_free: int) -> EvictionResult:
        start = time.time()
        candidates = sorted(
            [i for i in self._items if not i.pinned and i.evictable],
            key=lambda i: i.last_accessed,
        )
        return self._evict_from_candidates(
            candidates, tokens_to_free, EvictionStrategy.LRU, start
        )

    def _evict_lfu(self, tokens_to_free: int) -> EvictionResult:
        start = time.time()
        candidates = sorted(
            [i for i in self._items if not i.pinned and i.evictable],
            key=lambda i: i.access_count,
        )
        return self._evict_from_candidates(
            candidates, tokens_to_free, EvictionStrategy.LFU, start
        )

    def _evict_priority(self, tokens_to_free: int) -> EvictionResult:
        start = time.time()
        candidates = sorted(
            [i for i in self._items if not i.pinned and i.evictable],
            key=lambda i: i.priority,
        )
        return self._evict_from_candidates(
            candidates, tokens_to_free, EvictionStrategy.PRIORITY_BASED, start
        )

    def _evict_age(self, tokens_to_free: int) -> EvictionResult:
        start = time.time()
        candidates = sorted(
            [i for i in self._items if not i.pinned and i.evictable],
            key=lambda i: i.created_at,
        )
        return self._evict_from_candidates(
            candidates, tokens_to_free, EvictionStrategy.AGE_BASED, start
        )

    def _evict_from_candidates(
        self,
        candidates: List[EvictableItem],
        tokens_to_free: int,
        strategy: EvictionStrategy,
        start: float,
    ) -> EvictionResult:
        evicted: List[EvictableItem] = []
        freed = 0
        for item in candidates:
            if freed >= tokens_to_free:
                break
            evicted.append(item)
            freed += item.token_count

        retained = [i for i in self._items if i not in evicted]
        elapsed = (time.time() - start) * 1000

        result = EvictionResult(
            evicted=evicted,
            retained=retained,
            tokens_freed=freed,
            strategy_used=strategy,
            reason=EvictionReason.TOKEN_BUDGET,
            total_items_before=len(self._items),
            total_items_after=len(retained),
            eviction_time_ms=elapsed,
        )

        self._items = retained
        self._total_evicted += len(evicted)
        self._total_freed += freed
        self._eviction_history.append(result)

        return result

    def pin_item(self, item_id: str) -> bool:
        for item in self._items:
            if item.item_id == item_id:
                item.pinned = True
                return True
        return False

    def unpin_item(self, item_id: str) -> bool:
        for item in self._items:
            if item.item_id == item_id:
                item.pinned = False
                return True
        return False

    def get_eviction_history(self) -> List[EvictionResult]:
        return list(self._eviction_history)

    def suggest_eviction(self) -> Dict[str, Any]:
        suggestions: Dict[str, Any] = {
            "needs_eviction": self.needs_eviction(),
            "tokens_over": self.tokens_over_budget(),
            "total_tokens": self.total_tokens(),
            "budget": self._policy.token_budget,
            "evictable_count": sum(
                1 for i in self._items if not i.pinned and i.evictable
            ),
            "pinned_count": sum(1 for i in self._items if i.pinned),
            "candidates": [],
        }

        if self.needs_eviction():
            candidates = sorted(
                [i for i in self._items if not i.pinned and i.evictable],
                key=lambda i: i.eviction_score(),
            )
            for item in candidates[:5]:
                suggestions["candidates"].append({
                    "item_id": item.item_id,
                    "token_count": item.token_count,
                    "source": item.source_type,
                    "idle_seconds": int(item.idle_seconds()),
                    "access_count": item.access_count,
                })

        return suggestions
