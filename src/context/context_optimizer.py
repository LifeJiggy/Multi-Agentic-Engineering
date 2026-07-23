"""
Context Optimization Engine for Multi-Agent Engineering System.

Maximizes context quality within a token budget by scoring content relevance,
selecting optimal content subsets, and ordering items for maximum LLM utility.
Uses a multi-dimensional scoring model combining relevance, priority, recency,
frequency, and diversity.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ScoringDimension(Enum):
    """Dimensions used for content scoring."""
    RELEVANCE = auto()
    PRIORITY = auto()
    RECENCY = auto()
    FREQUENCY = auto()
    DIVERSITY = auto()


class SelectionStrategy(Enum):
    """Content selection strategies."""
    GREEDY = auto()
    GREEDY_DIVERSITY = auto()
    DYNAMIC_PROGRAMMING = auto()
    ROUND_ROBIN = auto()


class OptimizationPhase(Enum):
    """Phases of the optimization pipeline."""
    SCORING = auto()
    FILTERING = auto()
    SELECTION = auto()
    ORDERING = auto()
    VALIDATION = auto()


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class OptimizerConfig:
    """Configuration for the context optimizer."""
    max_tokens: int = 8192
    scoring_weights: Dict[str, float] = field(default_factory=lambda: {
        "relevance": 0.40,
        "priority": 0.25,
        "recency": 0.15,
        "frequency": 0.10,
        "diversity": 0.10,
    })
    min_relevance: float = 0.2
    diversity_penalty: float = 0.1
    enable_compression: bool = False
    compression_ratio: float = 0.7
    selection_strategy: SelectionStrategy = SelectionStrategy.GREEDY_DIVERSITY
    max_content_length: int = 4000
    dedup_threshold: float = 0.85
    priority_escalation_threshold: float = 0.9
    recency_half_life_hours: float = 6.0
    diversity_cluster_threshold: float = 0.7


@dataclass
class ContentItem:
    """A content item to be optimized for context inclusion."""
    content: str
    item_id: str
    source_type: str = "unknown"
    priority: int = 5
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    token_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    pinned: bool = False
    embedding: Optional[List[float]] = None
    relevance_score: float = 0.5
    content_hash: str = ""
    cluster_id: Optional[int] = None

    def __post_init__(self) -> None:
        if self.token_count == 0:
            self.token_count = max(1, len(self.content) // 4)
        if not self.content_hash:
            self.content_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        normalized = re.sub(r"\s+", " ", self.content.strip().lower())
        return hashlib.md5(normalized.encode()).hexdigest()[:16]

    def effective_priority(self, now: Optional[float] = None) -> float:
        """Calculate priority score with recency decay."""
        now = now or time.time()
        age_hours = (now - self.created_at) / 3600.0
        decay = math.exp(-age_hours * 0.05)
        return self.priority * decay

    def idle_seconds(self) -> float:
        return time.time() - self.last_accessed


@dataclass
class ScoredItem:
    """An item with its computed optimization score."""
    item: ContentItem
    relevance_score: float = 0.0
    priority_score: float = 0.0
    recency_score: float = 0.0
    frequency_score: float = 0.0
    diversity_score: float = 0.0
    combined_score: float = 0.0
    rank: int = 0


@dataclass
class OptimizedContext:
    """Result of context optimization."""
    selected_items: List[ContentItem]
    dropped_items: List[ContentItem]
    scores: Dict[str, float]
    total_tokens: int
    budget_used: float
    optimization_time_ms: float
    phases_completed: List[OptimizationPhase]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OptimizationMetrics:
    """Metrics collected during optimization."""
    items_input: int = 0
    items_filtered: int = 0
    items_selected: int = 0
    items_dropped: int = 0
    total_score: float = 0.0
    avg_score: float = 0.0
    score_variance: float = 0.0
    budget_utilization: float = 0.0
    phases: List[Tuple[OptimizationPhase, float]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

class RelevanceScorer:
    """Scores content items based on multiple relevance dimensions."""

    def __init__(self, config: OptimizerConfig) -> None:
        self.config = config
        self._query_terms: Set[str] = set()
        self._query_embedding: Optional[List[float]] = None

    def set_query(self, query: str, embedding: Optional[List[float]] = None) -> None:
        """Set the current query for relevance scoring."""
        self._query_terms = set(query.lower().split())
        self._query_embedding = embedding

    def score_relevance(self, item: ContentItem) -> float:
        """Score item relevance to the current query."""
        if self._query_embedding and item.embedding:
            return self._cosine_similarity(self._query_embedding, item.embedding)
        return self._text_relevance(item.content)

    def _text_relevance(self, content: str) -> float:
        if not self._query_terms:
            return 0.5
        content_lower = content.lower()
        content_words = set(content_lower.split())
        overlap = self._query_terms & content_words
        if not overlap:
            bigram_overlap = self._bigram_overlap(content_lower)
            return min(0.3, bigram_overlap * 0.5)
        jaccard = len(overlap) / max(len(self._query_terms | content_words), 1)
        coverage = len(overlap) / max(len(self._query_terms), 1)
        return min(1.0, jaccard * 0.4 + coverage * 0.6)

    def _bigram_overlap(self, content: str) -> float:
        content_bigrams = set()
        words = content.split()
        for i in range(len(words) - 1):
            content_bigrams.add(f"{words[i]} {words[i + 1]}")
        query_bigrams = set()
        query_list = list(self._query_terms)
        for i in range(len(query_list) - 1):
            query_bigrams.add(f"{query_list[i]} {query_list[i + 1]}")
        if not query_bigrams:
            return 0.0
        return len(content_bigrams & query_bigrams) / max(len(query_bigrams), 1)

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return max(0.0, min(1.0, dot / (norm_a * norm_b)))


class DiversityScorer:
    """Scores diversity of content items to avoid redundancy."""

    def __init__(self, config: OptimizerConfig) -> None:
        self.config = config
        self._selected_hashes: Set[str] = set()

    def reset(self) -> None:
        self._selected_hashes.clear()

    def score(self, item: ContentItem, already_selected: List[ContentItem]) -> float:
        """Score diversity — higher when item is novel relative to selected items."""
        if not already_selected:
            return 1.0
        min_similarity = 1.0
        for selected in already_selected:
            sim = self._jaccard_similarity(item.content, selected.content)
            min_similarity = min(min_similarity, sim)
        if item.content_hash in self._selected_hashes:
            return 0.0
        return max(0.0, 1.0 - min_similarity)

    def _jaccard_similarity(self, a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        return len(words_a & words_b) / len(words_a | words_b)

    def mark_selected(self, item: ContentItem) -> None:
        self._selected_hashes.add(item.content_hash)


class RecencyScorer:
    """Scores items based on how recently they were created or accessed."""

    def __init__(self, config: OptimizerConfig) -> None:
        self.half_life = config.recency_half_life_hours

    def score(self, item: ContentItem, now: Optional[float] = None) -> float:
        now = now or time.time()
        age_hours = (now - item.created_at) / 3600.0
        return math.exp(-age_hours * math.log(2) / self.half_life)

    def score_access(self, item: ContentItem, now: Optional[float] = None) -> float:
        now = now or time.time()
        idle_hours = (now - item.last_accessed) / 3600.0
        return math.exp(-idle_hours * math.log(2) / self.half_life)


class FrequencyScorer:
    """Scores items based on access frequency."""

    def __init__(self, max_access_count: int = 20) -> None:
        self.max_access = max_access_count

    def score(self, item: ContentItem) -> float:
        return min(1.0, math.log(1 + item.access_count) / math.log(1 + self.max_access))


class PriorityScorer:
    """Scores items based on their assigned priority."""

    def score(self, item: ContentItem, now: Optional[float] = None) -> float:
        now = now or time.time()
        age_hours = (now - item.created_at) / 3600.0
        decay = math.exp(-age_hours * 0.05)
        normalized = min(1.0, item.priority / 10.0)
        return normalized * decay


# ---------------------------------------------------------------------------
# Content Selector
# ---------------------------------------------------------------------------

class ContentSelector:
    """Selects optimal content subsets within a token budget."""

    def __init__(self, config: OptimizerConfig) -> None:
        self.config = config

    def select_greedy(
        self,
        scored: List[ScoredItem],
        max_tokens: int,
    ) -> Tuple[List[ScoredItem], List[ScoredItem]]:
        """Greedy selection: pick highest-scored items that fit the budget."""
        sorted_items = sorted(scored, key=lambda s: s.combined_score, reverse=True)
        selected: List[ScoredItem] = []
        dropped: List[ScoredItem] = []
        remaining = max_tokens

        for item in sorted_items:
            tokens = item.item.token_count
            if item.item.pinned or tokens <= remaining:
                selected.append(item)
                remaining -= tokens
            else:
                dropped.append(item)

        return selected, dropped

    def select_greedy_diversity(
        self,
        scored: List[ScoredItem],
        max_tokens: int,
    ) -> Tuple[List[ScoredItem], List[ScoredItem]]:
        """Greedy selection with diversity bonus to avoid redundant content."""
        selected: List[ScoredItem] = []
        dropped: List[ScoredItem] = []
        remaining = max_tokens
        candidates = list(scored)
        diversity_scorer = DiversityScorer(self.config)

        while candidates and remaining > 0:
            best_idx = -1
            best_adjusted = -1.0

            for i, item in enumerate(candidates):
                div_score = diversity_scorer.score(
                    item.item, [s.item for s in selected]
                )
                adjusted = (
                    item.combined_score * 0.7
                    + div_score * 0.3
                )
                if adjusted > best_adjusted:
                    best_adjusted = adjusted
                    best_idx = i

            if best_idx == -1:
                break

            best = candidates.pop(best_idx)
            if best.item.pinned or best.item.token_count <= remaining:
                selected.append(best)
                remaining -= best.item.token_count
                diversity_scorer.mark_selected(best.item)
            else:
                dropped.append(best)

        dropped.extend(candidates)
        return selected, dropped

    def select_round_robin(
        self,
        scored: List[ScoredItem],
        max_tokens: int,
    ) -> Tuple[List[ScoredItem], List[ScoredItem]]:
        """Round-robin selection across source types for balanced coverage."""
        by_source: Dict[str, List[ScoredItem]] = defaultdict(list)
        for item in scored:
            by_source[item.item.source_type].append(item)

        for source in by_source:
            by_source[source].sort(key=lambda s: s.combined_score, reverse=True)

        selected: List[ScoredItem] = []
        dropped: List[ScoredItem] = []
        remaining = max_tokens
        source_iters = {
            k: iter(v) for k, v in by_source.items()
        }

        while remaining > 0:
            added_any = False
            for source_type, it in list(source_iters.items()):
                try:
                    item = next(it)
                except StopIteration:
                    del source_iters[source_type]
                    continue

                if item.item.pinned or item.item.token_count <= remaining:
                    selected.append(item)
                    remaining -= item.item.token_count
                    added_any = True
                else:
                    dropped.append(item)

            if not added_any:
                break

        for it in source_iters.values():
            for item in it:
                dropped.append(item)

        return selected, dropped


# ---------------------------------------------------------------------------
# ContextOptimizer
# ---------------------------------------------------------------------------

class ContextOptimizer:
    """Optimizes context content for maximum quality within a token budget.

    The optimizer applies a multi-phase pipeline:
    1. Scoring — compute per-item scores across multiple dimensions
    2. Filtering — remove items below minimum relevance threshold
    3. Selection — choose items that fit within the token budget
    4. Ordering — arrange selected items for optimal LLM processing
    5. Validation — verify constraints and emit metrics
    """

    def __init__(self, config: Optional[OptimizerConfig] = None) -> None:
        self.config = config or OptimizerConfig()
        self._relevance_scorer = RelevanceScorer(self.config)
        self._diversity_scorer = DiversityScorer(self.config)
        self._recency_scorer = RecencyScorer(self.config)
        self._frequency_scorer = FrequencyScorer()
        self._priority_scorer = PriorityScorer()
        self._selector = ContentSelector(self.config)
        logger.info(
            "ContextOptimizer initialized: max_tokens=%d, strategy=%s",
            self.config.max_tokens,
            self.config.selection_strategy.name,
        )

    def optimize(
        self,
        items: List[ContentItem],
        budget: Optional[int] = None,
        query: Optional[str] = None,
    ) -> OptimizedContext:
        """Run the full optimization pipeline.

        Args:
            items: Content items to optimize.
            budget: Token budget override (defaults to config.max_tokens).
            query: Optional query for relevance scoring.

        Returns:
            OptimizedContext with selected items, scores, and metrics.
        """
        start = time.time()
        budget = budget or self.config.max_tokens
        phases: List[OptimizationPhase] = []

        if query:
            self._relevance_scorer.set_query(query)

        logger.info("Optimizing %d items with budget %d tokens", len(items), budget)

        # Phase 1: Scoring
        scored = self._score_items(items, query)
        phases.append(OptimizationPhase.SCORING)

        # Phase 2: Filtering
        filtered, filtered_out = self._filter_items(scored)
        phases.append(OptimizationPhase.FILTERING)

        # Phase 3: Selection
        selected, dropped_from_selection = self._select_items(filtered, budget)
        phases.append(OptimizationPhase.SELECTION)

        # Phase 4: Ordering
        ordered = self._order_items(selected)
        phases.append(OptimizationPhase.ORDERING)

        # Phase 5: Validation
        self._validate(ordered, budget)
        phases.append(OptimizationPhase.VALIDATION)

        total_tokens = sum(s.item.token_count for s in ordered)
        all_dropped = filtered_out + dropped_from_selection

        elapsed = (time.time() - start) * 1000
        scores = {
            "avg_combined": (
                sum(s.combined_score for s in ordered) / max(len(ordered), 1)
            ),
            "avg_relevance": (
                sum(s.relevance_score for s in ordered) / max(len(ordered), 1)
            ),
        }

        result = OptimizedContext(
            selected_items=[s.item for s in ordered],
            dropped_items=[d.item for d in all_dropped],
            scores=scores,
            total_tokens=total_tokens,
            budget_used=total_tokens / max(budget, 1),
            optimization_time_ms=elapsed,
            phases_completed=phases,
        )

        logger.info(
            "Optimization complete: %d selected, %d dropped, %d tokens (%.1f%% budget), %.1fms",
            len(result.selected_items),
            len(result.dropped_items),
            result.total_tokens,
            result.budget_used * 100,
            elapsed,
        )
        return result

    def _score_items(
        self,
        items: List[ContentItem],
        query: Optional[str],
    ) -> List[ScoredItem]:
        """Score all items across all dimensions."""
        now = time.time()
        scored: List[ScoredItem] = []

        for item in items:
            rel = self._relevance_scorer.score_relevance(item)
            pri = self._priority_scorer.score(item, now)
            rec = self._recency_scorer.score(item, now)
            freq = self._frequency_scorer.score(item)

            combined = (
                rel * self.config.scoring_weights.get("relevance", 0.4)
                + pri * self.config.scoring_weights.get("priority", 0.25)
                + rec * self.config.scoring_weights.get("recency", 0.15)
                + freq * self.config.scoring_weights.get("frequency", 0.1)
            )

            scored.append(ScoredItem(
                item=item,
                relevance_score=rel,
                priority_score=pri,
                recency_score=rec,
                frequency_score=freq,
                combined_score=combined,
            ))

        scored.sort(key=lambda s: s.combined_score, reverse=True)
        for i, s in enumerate(scored):
            s.rank = i + 1

        return scored

    def _filter_items(
        self,
        scored: List[ScoredItem],
    ) -> Tuple[List[ScoredItem], List[ScoredItem]]:
        """Filter out items below minimum relevance or with excessive length."""
        kept: List[ScoredItem] = []
        filtered: List[ScoredItem] = []

        for item in scored:
            if item.item.token_count > self.config.max_content_length:
                filtered.append(item)
                continue
            if item.combined_score < self.config.min_relevance and not item.item.pinned:
                filtered.append(item)
                continue
            kept.append(item)

        logger.debug(
            "Filtering: %d kept, %d filtered out",
            len(kept),
            len(filtered),
        )
        return kept, filtered

    def _select_items(
        self,
        scored: List[ScoredItem],
        budget: int,
    ) -> Tuple[List[ScoredItem], List[ScoredItem]]:
        """Select items using the configured selection strategy."""
        strategy = self.config.selection_strategy

        if strategy == SelectionStrategy.GREEDY:
            return self._selector.select_greedy(scored, budget)
        elif strategy == SelectionStrategy.GREEDY_DIVERSITY:
            return self._selector.select_greedy_diversity(scored, budget)
        elif strategy == SelectionStrategy.ROUND_ROBIN:
            return self._selector.select_round_robin(scored, budget)
        else:
            return self._selector.select_greedy(scored, budget)

    def _order_items(self, selected: List[ScoredItem]) -> List[ScoredItem]:
        """Order selected items for optimal LLM processing.

        Strategy: pinned items first, then by source type priority,
        then by combined score within each type.
        """
        source_order = {
            "system_prompt": 0,
            "instruction": 1,
            "current_query": 2,
            "retrieved_document": 3,
            "memory": 4,
            "conversation_history": 5,
            "tool_output": 6,
            "user_preference": 7,
            "unknown": 9,
        }

        def sort_key(s: ScoredItem) -> Tuple[int, int, float]:
            pinned = 0 if s.item.pinned else 1
            src = source_order.get(s.item.source_type, 9)
            return (pinned, src, -s.combined_score)

        return sorted(selected, key=sort_key)

    def _validate(
        self,
        selected: List[ScoredItem],
        budget: int,
    ) -> None:
        """Validate that the selected items respect the token budget."""
        total = sum(s.item.token_count for s in selected)
        if total > budget:
            logger.warning(
                "Selected items exceed budget: %d tokens > %d budget",
                total,
                budget,
            )

        seen_hashes: Set[str] = set()
        for s in selected:
            if s.item.content_hash in seen_hashes:
                logger.warning(
                    "Duplicate content detected in selection: %s",
                    s.item.item_id,
                )
            seen_hashes.add(s.item.content_hash)

    def score_relevance(self, item: ContentItem, query: str) -> float:
        """Public API: score a single item's relevance to a query."""
        self._relevance_scorer.set_query(query)
        return self._relevance_scorer.score_relevance(item)

    def calculate_priority_score(self, item: ContentItem) -> float:
        """Public API: calculate the priority score for an item."""
        return self._priority_scorer.score(item)

    def estimate_tokens(self, text: str) -> int:
        """Estimate token count for text using heuristic approximation."""
        return max(1, len(text) // 4)

    def get_metrics(self, items: List[ContentItem]) -> OptimizationMetrics:
        """Compute metrics for a set of items without running full optimization."""
        now = time.time()
        metrics = OptimizationMetrics(items_input=len(items))

        scores = []
        for item in items:
            rel = self._relevance_scorer.score_relevance(item)
            pri = self._priority_scorer.score(item, now)
            rec = self._recency_scorer.score(item, now)
            freq = self._frequency_scorer.score(item)
            combined = (
                rel * self.config.scoring_weights.get("relevance", 0.4)
                + pri * self.config.scoring_weights.get("priority", 0.25)
                + rec * self.config.scoring_weights.get("recency", 0.15)
                + freq * self.config.scoring_weights.get("frequency", 0.1)
            )
            scores.append(combined)

        if scores:
            metrics.total_score = sum(scores)
            metrics.avg_score = metrics.total_score / len(scores)
            metrics.score_variance = (
                sum((s - metrics.avg_score) ** 2 for s in scores) / len(scores)
            )

        return metrics

    def compress_item(self, item: ContentItem) -> ContentItem:
        """Compress a content item by truncating low-value sections."""
        content = item.content
        max_len = int(self.config.max_content_length * self.config.compression_ratio)

        if len(content) <= max_len:
            return item

        lines = content.split("\n")
        if len(lines) > 5:
            kept_lines = []
            char_count = 0
            for line in lines:
                if char_count + len(line) > max_len:
                    break
                kept_lines.append(line)
                char_count += len(line) + 1
            compressed_content = "\n".join(kept_lines)
        else:
            compressed_content = content[:max_len]

        return ContentItem(
            content=compressed_content,
            item_id=item.item_id + "_compressed",
            source_type=item.source_type,
            priority=item.priority,
            created_at=item.created_at,
            last_accessed=item.last_accessed,
            access_count=item.access_count,
            metadata={**item.metadata, "compressed": True, "original_id": item.item_id},
            pinned=item.pinned,
        )

    def batch_optimize(
        self,
        batch: List[Tuple[str, List[ContentItem]]],
    ) -> List[OptimizedContext]:
        """Optimize multiple query-item batches.

        Args:
            batch: List of (query, items) tuples to optimize independently.

        Returns:
            List of OptimizedContext, one per batch entry.
        """
        results = []
        for query, items in batch:
            result = self.optimize(items, query=query)
            results.append(result)
        return results

    def explain_score(self, item: ContentItem, query: Optional[str] = None) -> Dict[str, float]:
        """Return a breakdown of how an item's score is computed.

        Useful for debugging and tuning.
        """
        if query:
            self._relevance_scorer.set_query(query)

        now = time.time()
        return {
            "relevance": self._relevance_scorer.score_relevance(item),
            "priority": self._priority_scorer.score(item, now),
            "recency": self._recency_scorer.score(item, now),
            "frequency": self._frequency_scorer.score(item),
            "combined": (
                self._relevance_scorer.score_relevance(item)
                * self.config.scoring_weights.get("relevance", 0.4)
                + self._priority_scorer.score(item, now)
                * self.config.scoring_weights.get("priority", 0.25)
                + self._recency_scorer.score(item, now)
                * self.config.scoring_weights.get("recency", 0.15)
                + self._frequency_scorer.score(item)
                * self.config.scoring_weights.get("frequency", 0.1)
            ),
        }

    def update_weights(self, weights: Dict[str, float]) -> None:
        """Update scoring weights at runtime.

        Args:
            weights: New weight values (keys: relevance, priority, recency, frequency, diversity).
        """
        total = sum(weights.values())
        if total > 0:
            normalized = {k: v / total for k, v in weights.items()}
        else:
            normalized = weights

        self.config.scoring_weights.update(normalized)
        logger.info("Scoring weights updated: %s", normalized)

    def reset(self) -> None:
        """Reset optimizer state (clears scorer caches)."""
        self._diversity_scorer.reset()
        self._relevance_scorer.set_query("")
        logger.debug("ContextOptimizer state reset")