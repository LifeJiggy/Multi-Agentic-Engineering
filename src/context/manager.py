"""
Context Window Manager for Multi-Agent Engineering System.

Provides token-aware assembly, priority-based content selection, multi-source
merging, and context window utilization optimization.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class ContentPriority(Enum):
    """Priority levels for context content."""
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4
    BACKGROUND = 5


class SourceType(Enum):
    """Types of context sources."""
    SYSTEM_PROMPT = auto()
    CONVERSATION_HISTORY = auto()
    RETRIEVED_DOCUMENT = auto()
    CURRENT_QUERY = auto()
    MEMORY = auto()
    TOOL_OUTPUT = auto()
    USER_PREFERENCE = auto()
    INSTRUCTION = auto()


@dataclass
class ContextItem:
    """A single piece of content for the context window."""
    content: str
    source_type: SourceType
    priority: ContentPriority
    token_count: int
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    item_id: str = ""
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    pinned: bool = False
    decay_score: float = 1.0

    def access(self) -> None:
        """Record an access event."""
        self.last_accessed = time.time()
        self.access_count += 1

    def effective_priority(self, now: float | None = None) -> float:
        """Calculate effective priority combining base priority and decay."""
        now = now or time.time()
        age_hours = (now - self.timestamp) / 3600.0
        self.decay_score = max(0.1, 1.0 / (1.0 + age_hours * 0.05))
        base = 6 - self.priority.value
        return base * self.decay_score * (1.0 + min(self.access_count, 10) * 0.05)


@dataclass
class ContextBudget:
    """Token budget allocation for different source types."""
    total_tokens: int = 8192
    reserved_tokens: int = 512
    allocations: Dict[SourceType, float] = field(default_factory=lambda: {
        SourceType.SYSTEM_PROMPT: 0.15,
        SourceType.CURRENT_QUERY: 0.10,
        SourceType.CONVERSATION_HISTORY: 0.30,
        SourceType.RETRIEVED_DOCUMENT: 0.25,
        SourceType.MEMORY: 0.10,
        SourceType.TOOL_OUTPUT: 0.05,
        SourceType.USER_PREFERENCE: 0.03,
        SourceType.INSTRUCTION: 0.02,
    })

    @property
    def available_tokens(self) -> int:
        return self.total_tokens - self.reserved_tokens

    def allocation_tokens(self, source_type: SourceType) -> int:
        pct = self.allocations.get(source_type, 0.05)
        return int(self.available_tokens * pct)


@dataclass
class AssemblyResult:
    """Result of context assembly."""
    assembled_text: str
    total_tokens: int
    budget: ContextBudget
    items_used: List[ContextItem]
    items_dropped: List[ContextItem]
    utilization: float
    source_breakdown: Dict[str, int]
    assembly_time_ms: float = 0.0


class TokenCounter:
    """Estimates token counts for text content."""

    def __init__(self, chars_per_token: float = 4.0) -> None:
        self._chars_per_token = chars_per_token
        self._cache: Dict[str, int] = {}

    def count(self, text: str) -> int:
        if text in self._cache:
            return self._cache[text]
        count = max(1, int(len(text) / self._chars_per_token))
        self._cache[text] = count
        if len(self._cache) > 10000:
            keys = list(self._cache.keys())[:5000]
            for k in keys:
                del self._cache[k]
        return count

    def count_batch(self, texts: Sequence[str]) -> List[int]:
        return [self.count(t) for t in texts]

    def fits(self, text: str, budget: int) -> bool:
        return self.count(text) <= budget


class ContextWindowManager:
    """
    Manages assembly of context windows with token awareness and priority.

    Orchestrates multiple content sources, applies priority-based selection,
    handles deduplication, and optimizes token budget utilization.
    """

    def __init__(
        self,
        token_counter: TokenCounter | None = None,
        budget: ContextBudget | None = None,
        dedup_threshold: float = 0.85,
    ) -> None:
        self._counter = token_counter or TokenCounter()
        self._budget = budget or ContextBudget()
        self._dedup_threshold = dedup_threshold
        self._items: List[ContextItem] = []
        self._stats = {
            "total_assemblies": 0,
            "total_tokens_used": 0,
            "total_items_processed": 0,
            "total_items_dropped": 0,
            "avg_utilization": 0.0,
        }
        self._source_generators: Dict[SourceType, Callable[[], List[ContextItem]]] = {}
        self._post_processors: List[Callable[[List[ContextItem]], List[ContextItem]]] = []
        logger.info(
            "ContextWindowManager initialized: budget=%d, dedup_threshold=%.2f",
            self._budget.total_tokens,
            self._dedup_threshold,
        )

    @property
    def budget(self) -> ContextBudget:
        return self._budget

    @budget.setter
    def budget(self, value: ContextBudget) -> None:
        self._budget = value

    @property
    def stats(self) -> Dict[str, Any]:
        return dict(self._stats)

    def register_source(
        self, source_type: SourceType, generator: Callable[[], List[ContextItem]]
    ) -> None:
        self._source_generators[source_type] = generator
        logger.debug("Registered source generator for %s", source_type.name)

    def register_post_processor(
        self, processor: Callable[[List[ContextItem]], List[ContextItem]]
    ) -> None:
        self._post_processors.append(processor)

    def add_item(self, item: ContextItem) -> None:
        if item.token_count <= 0:
            item.token_count = self._counter.count(item.content)
        self._items.append(item)

    def add_items(self, items: List[ContextItem]) -> None:
        for item in items:
            self.add_item(item)

    def clear(self) -> None:
        self._items.clear()

    def clear_by_source(self, source_type: SourceType) -> None:
        self._items = [i for i in self._items if i.source_type != source_type]

    def remove_item(self, item_id: str) -> bool:
        for idx, item in enumerate(self._items):
            if item.item_id == item_id:
                self._items.pop(idx)
                return True
        return False

    def get_items(self, source_type: SourceType | None = None) -> List[ContextItem]:
        if source_type is None:
            return list(self._items)
        return [i for i in self._items if i.source_type == source_type]

    def _collect_from_sources(self) -> List[ContextItem]:
        items: List[ContextItem] = []
        for source_type, generator in self._source_generators.items():
            try:
                generated = generator()
                for item in generated:
                    if item.token_count <= 0:
                        item.token_count = self._counter.count(item.content)
                items.extend(generated)
            except Exception:
                logger.exception("Failed to collect from source %s", source_type.name)
        return items

    def _deduplicate(self, items: List[ContextItem]) -> List[ContextItem]:
        if not items or self._dedup_threshold >= 1.0:
            return items
        unique: List[ContextItem] = []
        seen_hashes: Dict[int, ContextItem] = {}
        for item in items:
            content_hash = hash(item.content[:200])
            is_dup = False
            for existing_hash, existing_item in list(seen_hashes.items()):
                if abs(content_hash - existing_hash) < 100:
                    overlap = self._compute_overlap(item.content, existing_item.content)
                    if overlap >= self._dedup_threshold:
                        if item.priority.value < existing_item.priority.value:
                            seen_hashes.pop(existing_hash, None)
                            unique = [u for u in unique if u.item_id != existing_item.item_id]
                        else:
                            is_dup = True
                            break
            if not is_dup:
                unique.append(item)
                seen_hashes[content_hash] = item
        dropped = len(items) - len(unique)
        if dropped > 0:
            logger.debug("Deduplication removed %d items", dropped)
        return unique

    def _compute_overlap(self, text_a: str, text_b: str) -> float:
        if not text_a or not text_b:
            return 0.0
        words_a = set(text_a.lower().split())
        words_b = set(text_b.lower().split())
        if not words_a or not words_b:
            return 0.0
        intersection = words_a & words_b
        union = words_a | words_b
        return len(intersection) / len(union) if union else 0.0

    def _select_by_priority(
        self, items: List[ContextItem], token_budget: int
    ) -> Tuple[List[ContextItem], List[ContextItem]]:
        source_budgets: Dict[SourceType, int] = {}
        for st in SourceType:
            source_budgets[st] = self._budget.allocation_tokens(st)
        selected: List[ContextItem] = []
        dropped: List[ContextItem] = []
        source_tokens: Dict[SourceType, int] = defaultdict(int)
        remaining_budget = token_budget

        sorted_items = sorted(items, key=lambda i: i.effective_priority(), reverse=True)

        pinned = [i for i in sorted_items if i.pinned]
        for item in pinned:
            if source_tokens[item.source_type] + item.token_count <= source_budgets.get(
                item.source_type, remaining_budget
            ):
                selected.append(item)
                source_tokens[item.source_type] += item.token_count
                remaining_budget -= item.token_count

        for item in sorted_items:
            if item in selected:
                continue
            if remaining_budget <= 0:
                dropped.append(item)
                continue
            source_cap = source_budgets.get(item.source_type, remaining_budget)
            if source_tokens[item.source_type] + item.token_count <= source_cap:
                selected.append(item)
                source_tokens[item.source_type] += item.token_count
                remaining_budget -= item.token_count
            else:
                dropped.append(item)

        return selected, dropped

    def _format_items(self, items: List[ContextItem]) -> str:
        sections: Dict[SourceType, List[ContextItem]] = defaultdict(list)
        for item in items:
            sections[item.source_type].append(item)

        order = [
            SourceType.SYSTEM_PROMPT,
            SourceType.INSTRUCTION,
            SourceType.USER_PREFERENCE,
            SourceType.MEMORY,
            SourceType.RETRIEVED_DOCUMENT,
            SourceType.CONVERSATION_HISTORY,
            SourceType.TOOL_OUTPUT,
            SourceType.CURRENT_QUERY,
        ]

        parts: List[str] = []
        for source_type in order:
            if source_type not in sections:
                continue
            group = sections[source_type]
            if source_type == SourceType.SYSTEM_PROMPT:
                for item in group:
                    parts.append(item.content)
            elif source_type == SourceType.CONVERSATION_HISTORY:
                for item in group:
                    parts.append(item.content)
            else:
                for item in group:
                    parts.append(item.content)

        return "\n\n".join(parts)

    def assemble(self, extra_items: List[ContextItem] | None = None) -> AssemblyResult:
        start_time = time.time()

        all_items = list(self._items)
        source_items = self._collect_from_sources()
        all_items.extend(source_items)
        if extra_items:
            for item in extra_items:
                if item.token_count <= 0:
                    item.token_count = self._counter.count(item.content)
            all_items.extend(extra_items)

        for proc in self._post_processors:
            try:
                all_items = proc(all_items)
            except Exception:
                logger.exception("Post-processor failed")

        deduped = self._deduplicate(all_items)
        selected, dropped = self._select_by_priority(deduped, self._budget.available_tokens)
        assembled_text = self._format_items(selected)
        total_tokens = self._counter.count(assembled_text)

        source_breakdown: Dict[str, int] = {}
        for item in selected:
            key = item.source_type.name
            source_breakdown[key] = source_breakdown.get(key, 0) + item.token_count

        utilization = total_tokens / self._budget.available_tokens if self._budget.available_tokens > 0 else 0.0
        elapsed_ms = (time.time() - start_time) * 1000

        self._stats["total_assemblies"] += 1
        self._stats["total_tokens_used"] += total_tokens
        self._stats["total_items_processed"] += len(all_items)
        self._stats["total_items_dropped"] += len(dropped)
        n = self._stats["total_assemblies"]
        self._stats["avg_utilization"] = (
            self._stats["avg_utilization"] * (n - 1) + utilization
        ) / n

        result = AssemblyResult(
            assembled_text=assembled_text,
            total_tokens=total_tokens,
            budget=self._budget,
            items_used=selected,
            items_dropped=dropped,
            utilization=utilization,
            source_breakdown=source_breakdown,
            assembly_time_ms=elapsed_ms,
        )

        logger.info(
            "Context assembled: %d tokens, %.1f%% utilization, %d items used, %d dropped, %.1fms",
            total_tokens,
            utilization * 100,
            len(selected),
            len(dropped),
            elapsed_ms,
        )

        return result

    def optimize_utilization(self) -> Dict[str, Any]:
        analysis: Dict[str, Any] = {
            "current_items": len(self._items),
            "total_tokens": sum(i.token_count for i in self._items),
            "budget": self._budget.available_tokens,
            "source_distribution": {},
            "priority_distribution": {},
            "recommendations": [],
        }

        for item in self._items:
            src = item.source_type.name
            analysis["source_distribution"][src] = (
                analysis["source_distribution"].get(src, 0) + 1
            )
            pri = item.priority.name
            analysis["priority_distribution"][pri] = (
                analysis["priority_distribution"].get(pri, 0) + 1
            )

        total_tokens = analysis["total_tokens"]
        if total_tokens > self._budget.available_tokens:
            analysis["recommendations"].append(
                f"Over budget by {total_tokens - self._budget.available_tokens} tokens. "
                "Consider evicting low-priority items."
            )

        for src_name, count in analysis["source_distribution"].items():
            src_type = SourceType[src_name]
            alloc = self._budget.allocation_tokens(src_type)
            used = sum(
                i.token_count for i in self._items if i.source_type == src_type
            )
            if used > alloc * 1.5:
                analysis["recommendations"].append(
                    f"{src_name} uses {used} tokens but budget is {alloc}. "
                    "Consider trimming or increasing allocation."
                )

        pinned_count = sum(1 for i in self._items if i.pinned)
        if pinned_count > len(self._items) * 0.5:
            analysis["recommendations"].append(
                "Over 50% of items are pinned, limiting eviction flexibility."
            )

        return analysis

    def get_window_preview(self, max_chars: int = 2000) -> str:
        result = self.assemble()
        text = result.assembled_text
        if len(text) <= max_chars:
            return text
        truncated = text[:max_chars]
        return truncated + f"\n... ({len(text) - max_chars} chars truncated)"

    def estimate_tokens(self, text: str) -> int:
        return self._counter.count(text)

    def can_fit(self, text: str) -> bool:
        current_tokens = sum(i.token_count for i in self._items)
        new_tokens = self._counter.count(text)
        return (current_tokens + new_tokens) <= self._budget.available_tokens
