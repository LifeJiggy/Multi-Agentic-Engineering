"""
Few-Shot Example Manager for the Multi-Agent Engineering System.

Provides dynamic example selection by query similarity, diversity enforcement,
token-budget-aware packing, and example versioning.

Example usage::

    mgr = FewShotManager(max_tokens=2048)
    mgr.add_example("classification", FewShotExample(
        input="I love this product",
        output="positive",
        label="sentiment_positive",
    ))
    examples = mgr.select_examples("classification", "This is great", k=3)
"""

from __future__ import annotations

import hashlib
import logging
import math
import random
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------


class ExampleStatus(Enum):
    """Lifecycle status of a few-shot example."""

    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


class SelectionStrategy(Enum):
    """Strategy for selecting few-shot examples."""

    RANDOM = "random"
    SIMILARITY = "similarity"
    DIVERSITY = "diversity"
    HYBRID = "hybrid"
    ROUND_ROBIN = "round_robin"
    WEIGHTED = "weighted"


class DiversityMetric(Enum):
    """Metric used for diversity enforcement."""

    LABEL = "label"
    INPUT_LENGTH = "input_length"
    VOCABULARY = "vocabulary"
    SEMANTIC = "semantic"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class FewShotExample:
    """A single few-shot example."""

    id: str
    input: str
    output: str
    label: str = ""
    task: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    version: int = 1
    status: ExampleStatus = ExampleStatus.ACTIVE
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    token_count: int = 0
    quality_score: float = 1.0
    use_count: int = 0
    last_used_at: Optional[float] = None
    tags: Set[str] = field(default_factory=set)
    embedding: Optional[List[float]] = None

    def __post_init__(self) -> None:
        if self.token_count == 0:
            self.token_count = self._estimate_tokens()

    def _estimate_tokens(self) -> int:
        text = f"{self.input} {self.output}"
        return max(1, len(text) // 4)

    def to_prompt_pair(self, input_label: str = "Input", output_label: str = "Output") -> str:
        return f"{input_label}: {self.input}\n{output_label}: {self.output}"

    def increment_use(self) -> None:
        self.use_count += 1
        self.last_used_at = time.time()


@dataclass
class ExampleSet:
    """A named collection of few-shot examples for a task."""

    name: str
    task: str
    examples: List[FewShotExample] = field(default_factory=list)
    max_examples: int = 10
    created_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def active_examples(self) -> List[FewShotExample]:
        return [e for e in self.examples if e.status == ExampleStatus.ACTIVE]

    def add(self, example: FewShotExample) -> None:
        example.task = self.task
        self.examples.append(example)

    def remove(self, example_id: str) -> bool:
        before = len(self.examples)
        self.examples = [e for e in self.examples if e.id != example_id]
        return len(self.examples) < before

    def get(self, example_id: str) -> Optional[FewShotExample]:
        for e in self.examples:
            if e.id == example_id:
                return e
        return None


@dataclass
class SelectionConfig:
    """Configuration for example selection."""

    strategy: SelectionStrategy = SelectionStrategy.HYBRID
    k: int = 5
    max_tokens: int = 2048
    diversity_metric: DiversityMetric = DiversityMetric.LABEL
    diversity_weight: float = 0.3
    similarity_weight: float = 0.5
    recency_weight: float = 0.1
    quality_weight: float = 0.1
    exclude_labels: Set[str] = field(default_factory=set)
    require_labels: Set[str] = field(default_factory=set)
    random_seed: Optional[int] = None


@dataclass
class SelectionResult:
    """Result of example selection."""

    examples: List[FewShotExample]
    strategy_used: SelectionStrategy
    total_tokens: int
    query_tokens: int
    remaining_tokens: int
    diversity_score: float = 0.0
    similarity_scores: Dict[str, float] = field(default_factory=dict)
    selection_time_ms: float = 0.0

    def to_prompt_pairs(
        self,
        input_label: str = "Input",
        output_label: str = "Output",
        separator: str = "\n\n",
    ) -> str:
        return separator.join(
            e.to_prompt_pair(input_label, output_label) for e in self.examples
        )


# ---------------------------------------------------------------------------
# Similarity Functions
# ---------------------------------------------------------------------------


def _tokenize_simple(text: str) -> List[str]:
    return re.findall(r"\w+", text.lower())


def _jaccard_similarity(a: str, b: str) -> float:
    tokens_a = set(_tokenize_simple(a))
    tokens_b = set(_tokenize_simple(b))
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union) if union else 0.0


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _tfidf_similarity(a: str, b: str) -> float:
    tokens_a = _tokenize_simple(a)
    tokens_b = _tokenize_simple(b)
    if not tokens_a or not tokens_b:
        return 0.0
    vocab = set(tokens_a) | set(tokens_b)
    tf_a = {t: tokens_a.count(t) / len(tokens_a) for t in vocab}
    tf_b = {t: tokens_b.count(t) / len(tokens_b) for t in vocab}
    dot = sum(tf_a[t] * tf_b[t] for t in vocab)
    norm_a = math.sqrt(sum(v * v for v in tf_a.values()))
    norm_b = math.sqrt(sum(v * v for v in tf_b.values()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


# ---------------------------------------------------------------------------
# FewShotManager
# ---------------------------------------------------------------------------


class FewShotManager:
    """Manages few-shot example sets, selection, diversity, and packing.

    Args:
        max_tokens: Default token budget for prompt construction.
        default_strategy: Default selection strategy.
        cache_selections: Whether to cache selection results.
    """

    def __init__(
        self,
        max_tokens: int = 2048,
        default_strategy: SelectionStrategy = SelectionStrategy.HYBRID,
        cache_selections: bool = True,
    ) -> None:
        self._example_sets: Dict[str, ExampleSet] = {}
        self._all_examples: Dict[str, FewShotExample] = {}
        self._max_tokens = max_tokens
        self._default_strategy = default_strategy
        self._cache_enabled = cache_selections
        self._selection_cache: Dict[str, SelectionResult] = {}
        self._selection_count = 0
        self._lock = threading.Lock()
        logger.info(
            "FewShotManager initialised (tokens=%d, strategy=%s)",
            max_tokens,
            default_strategy.value,
        )

    # -- Example set management ---------------------------------------------

    def create_example_set(
        self, name: str, task: str, max_examples: int = 10
    ) -> ExampleSet:
        with self._lock:
            example_set = ExampleSet(name=name, task=task, max_examples=max_examples)
            self._example_sets[name] = example_set
            logger.info("Example set '%s' created for task '%s'", name, task)
            return example_set

    def get_example_set(self, name: str) -> Optional[ExampleSet]:
        return self._example_sets.get(name)

    def delete_example_set(self, name: str) -> bool:
        es = self._example_sets.pop(name, None)
        if es:
            for ex in es.examples:
                self._all_examples.pop(ex.id, None)
        return es is not None

    def list_example_sets(self, task: Optional[str] = None) -> List[str]:
        if task:
            return [n for n, es in self._example_sets.items() if es.task == task]
        return list(self._example_sets.keys())

    # -- Example management -------------------------------------------------

    def add_example(
        self,
        set_name: str,
        example: FewShotExample,
    ) -> FewShotExample:
        with self._lock:
            es = self._example_sets.get(set_name)
            if es is None:
                raise ValueError(f"Example set '{set_name}' not found")

            if not example.id:
                example.id = self._generate_id(example)

            if len(es.examples) >= es.max_examples:
                logger.warning(
                    "Example set '%s' full (%d/%d), oldest active example will be deprecated",
                    set_name,
                    len(es.examples),
                    es.max_examples,
                )
                self._deactivate_oldest(es)

            es.add(example)
            self._all_examples[example.id] = example
            self._invalidate_cache(set_name)
            logger.debug("Example '%s' added to set '%s'", example.id, set_name)
            return example

    def add_examples_bulk(
        self, set_name: str, examples: List[FewShotExample]
    ) -> List[FewShotExample]:
        added = []
        for ex in examples:
            try:
                self.add_example(set_name, ex)
                added.append(ex)
            except ValueError as exc:
                logger.error("Failed to add example: %s", exc)
        return added

    def update_example(
        self, example_id: str, **kwargs: Any
    ) -> Optional[FewShotExample]:
        example = self._all_examples.get(example_id)
        if example is None:
            return None
        for key, value in kwargs.items():
            if hasattr(example, key):
                setattr(example, key, value)
        example.updated_at = time.time()
        example.version += 1
        example.token_count = example._estimate_tokens()
        self._invalidate_all_caches()
        return example

    def remove_example(self, set_name: str, example_id: str) -> bool:
        es = self._example_sets.get(set_name)
        if es is None:
            return False
        removed = es.remove(example_id)
        if removed:
            self._all_examples.pop(example_id, None)
            self._invalidate_cache(set_name)
        return removed

    def get_example(self, example_id: str) -> Optional[FewShotExample]:
        return self._all_examples.get(example_id)

    def deprecate_example(self, example_id: str) -> bool:
        example = self._all_examples.get(example_id)
        if example is None:
            return False
        example.status = ExampleStatus.DEPRECATED
        self._invalidate_all_caches()
        return True

    def archive_example(self, example_id: str) -> bool:
        example = self._all_examples.get(example_id)
        if example is None:
            return False
        example.status = ExampleStatus.ARCHIVED
        self._invalidate_all_caches()
        return True

    # -- Selection ----------------------------------------------------------

    def select_examples(
        self,
        set_name: str,
        query: str,
        *,
        k: Optional[int] = None,
        config: Optional[SelectionConfig] = None,
    ) -> SelectionResult:
        """Select the best few-shot examples for a given query."""
        start = time.monotonic()
        cfg = config or SelectionConfig(strategy=self._default_strategy, k=k or 5)
        if k:
            cfg.k = k

        es = self._example_sets.get(set_name)
        if es is None:
            return SelectionResult(
                examples=[], strategy_used=cfg.strategy, total_tokens=0, query_tokens=0,
                remaining_tokens=cfg.max_tokens,
            )

        active = es.active_examples
        if not active:
            return SelectionResult(
                examples=[], strategy_used=cfg.strategy, total_tokens=0, query_tokens=0,
                remaining_tokens=cfg.max_tokens,
            )

        cache_key = self._selection_cache_key(set_name, query, cfg)
        if self._cache_enabled and cache_key in self._selection_cache:
            cached = self._selection_cache[cache_key]
            cached.selection_time_ms = (time.monotonic() - start) * 1000
            return cached

        query_tokens = max(1, len(query) // 4)
        candidates = self._filter_candidates(active, cfg)
        scored = self._score_candidates(candidates, query, cfg)
        selected = self._pack_by_tokens(scored, cfg.k, cfg.max_tokens - query_tokens, cfg)

        result = SelectionResult(
            examples=selected,
            strategy_used=cfg.strategy,
            total_tokens=sum(e.token_count for e in selected),
            query_tokens=query_tokens,
            remaining_tokens=cfg.max_tokens - query_tokens - sum(e.token_count for e in selected),
            selection_time_ms=(time.monotonic() - start) * 1000,
        )

        for ex in selected:
            ex.increment_use()

        if self._cache_enabled:
            self._selection_cache[cache_key] = result

        self._selection_count += 1
        logger.debug(
            "Selected %d examples (%d tokens) in %.1fms",
            len(selected),
            result.total_tokens,
            result.selection_time_ms,
        )
        return result

    def select_diverse_examples(
        self,
        set_name: str,
        query: str,
        *,
        k: int = 5,
        diversity_threshold: float = 0.3,
    ) -> SelectionResult:
        """Select examples enforcing minimum diversity."""
        cfg = SelectionConfig(
            strategy=SelectionStrategy.DIVERSITY,
            k=k,
            max_tokens=self._max_tokens,
            diversity_weight=diversity_threshold,
        )
        return self.select_examples(set_name, query, config=cfg)

    def format_examples_for_prompt(
        self,
        selection: SelectionResult,
        *,
        input_label: str = "Input",
        output_label: str = "Output",
        system_prefix: str = "Here are some examples:\n\n",
        separator: str = "\n---\n\n",
    ) -> str:
        """Format selected examples into a prompt-ready string."""
        if not selection.examples:
            return ""
        pairs = selection.to_prompt_pairs(input_label, output_label, separator)
        return system_prefix + pairs

    # -- Statistics ---------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        total_examples = len(self._all_examples)
        active = sum(1 for e in self._all_examples.values() if e.status == ExampleStatus.ACTIVE)
        return {
            "example_sets": len(self._example_sets),
            "total_examples": total_examples,
            "active_examples": active,
            "total_selections": self._selection_count,
            "cache_enabled": self._cache_enabled,
            "default_max_tokens": self._max_tokens,
        }

    def get_example_usage_stats(self) -> List[Dict[str, Any]]:
        stats = []
        for ex in sorted(self._all_examples.values(), key=lambda e: e.use_count, reverse=True):
            stats.append({
                "id": ex.id,
                "label": ex.label,
                "use_count": ex.use_count,
                "quality_score": ex.quality_score,
                "version": ex.version,
                "status": ex.status.value,
            })
        return stats

    # -- Import / Export ----------------------------------------------------

    def export_examples(self, set_name: str) -> Optional[List[Dict[str, Any]]]:
        es = self._example_sets.get(set_name)
        if es is None:
            return None
        return [
            {
                "id": e.id,
                "input": e.input,
                "output": e.output,
                "label": e.label,
                "task": e.task,
                "version": e.version,
                "status": e.status.value,
                "quality_score": e.quality_score,
                "tags": sorted(e.tags),
                "metadata": e.metadata,
            }
            for e in es.examples
        ]

    def import_examples(
        self, set_name: str, data: List[Dict[str, Any]]
    ) -> List[FewShotExample]:
        examples = []
        for item in data:
            example = FewShotExample(
                id=item.get("id", ""),
                input=item["input"],
                output=item["output"],
                label=item.get("label", ""),
                task=item.get("task", ""),
                version=item.get("version", 1),
                status=ExampleStatus(item.get("status", "active")),
                quality_score=item.get("quality_score", 1.0),
                tags=set(item.get("tags", [])),
                metadata=item.get("metadata", {}),
            )
            self.add_example(set_name, example)
            examples.append(example)
        return examples

    # -- Private helpers ----------------------------------------------------

    def _generate_id(self, example: FewShotExample) -> str:
        raw = f"{example.input}:{example.output}:{time.time()}"
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def _deactivate_oldest(self, es: ExampleSet) -> None:
        active = [e for e in es.examples if e.status == ExampleStatus.ACTIVE]
        if active:
            oldest = min(active, key=lambda e: e.created_at)
            oldest.status = ExampleStatus.DEPRECATED

    def _filter_candidates(
        self, examples: List[FewShotExample], cfg: SelectionConfig
    ) -> List[FewShotExample]:
        candidates = [e for e in examples if e.status == ExampleStatus.ACTIVE]
        if cfg.exclude_labels:
            candidates = [e for e in candidates if e.label not in cfg.exclude_labels]
        if cfg.require_labels:
            candidates = [e for e in candidates if e.label in cfg.require_labels]
        return candidates

    def _score_candidates(
        self,
        candidates: List[FewShotExample],
        query: str,
        cfg: SelectionConfig,
    ) -> List[Tuple[FewShotExample, float]]:
        scored: List[Tuple[FewShotExample, float]] = []
        for ex in candidates:
            sim = self._compute_similarity(ex, query, cfg)
            quality = ex.quality_score
            recency = self._recency_score(ex)
            score = (
                cfg.similarity_weight * sim
                + cfg.quality_weight * quality
                + cfg.recency_weight * recency
            )
            scored.append((ex, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored

    def _compute_similarity(
        self, example: FewShotExample, query: str, cfg: SelectionConfig
    ) -> float:
        if example.embedding is not None:
            query_tokens = _tokenize_simple(query)
            return 0.5
        return _jaccard_similarity(example.input, query)

    def _recency_score(self, example: FewShotExample) -> float:
        if example.last_used_at is None:
            return 1.0
        age_hours = (time.time() - example.last_used_at) / 3600.0
        return 1.0 / (1.0 + math.log1p(age_hours))

    def _pack_by_tokens(
        self,
        scored: List[Tuple[FewShotExample, float]],
        max_k: int,
        max_tokens: int,
        cfg: SelectionConfig,
    ) -> List[FewShotExample]:
        selected: List[FewShotExample] = []
        total_tokens = 0
        labels_seen: Set[str] = set()

        for example, _score in scored:
            if len(selected) >= max_k:
                break
            if total_tokens + example.token_count > max_tokens:
                continue
            if cfg.diversity_weight > 0 and example.label in labels_seen:
                continue
            selected.append(example)
            total_tokens += example.token_count
            labels_seen.add(example.label)

        if cfg.diversity_weight > 0 and len(selected) < max_k:
            for example, _score in scored:
                if len(selected) >= max_k:
                    break
                if example in selected:
                    continue
                if total_tokens + example.token_count > max_tokens:
                    continue
                selected.append(example)
                total_tokens += example.token_count

        return selected

    def _selection_cache_key(
        self, set_name: str, query: str, cfg: SelectionConfig
    ) -> str:
        raw = f"{set_name}:{query}:{cfg.strategy.value}:{cfg.k}:{cfg.max_tokens}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _invalidate_cache(self, set_name: str) -> None:
        keys_to_remove = [k for k in self._selection_cache if k.startswith(set_name)]
        for k in keys_to_remove:
            del self._selection_cache[k]

    def _invalidate_all_caches(self) -> None:
        self._selection_cache.clear()
