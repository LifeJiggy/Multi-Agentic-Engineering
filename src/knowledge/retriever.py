"""
Knowledge retrieval subsystem.

Provides multiple retrieval strategies (semantic, keyword, hybrid) with
contextual awareness, result ranking, diversity enforcement, and
configurable scoring pipelines. Designed to plug into any knowledge store
with an associated index.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Set,
    Sequence,
    Tuple,
    TypeVar,
    Union,
)

from .base import (
    BaseKnowledgeStore,
    InMemoryKnowledgeStore,
    KnowledgeItem,
    KnowledgeMetadata,
    KnowledgeStatus,
    KnowledgeType,
)
from .indexer import (
    FullTextIndex,
    KnowledgeIndexer,
    SemanticIndex,
    CategoryIndex,
    SourceIndex,
    tokenize,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Retrieval Result
# ---------------------------------------------------------------------------

@dataclass
class RetrievalResult:
    """A single retrieval result with scoring information."""

    item: KnowledgeItem
    score: float = 0.0
    explanation: Dict[str, float] = field(default_factory=dict)
    rank: int = 0
    retrieval_time_ms: float = 0.0

    @property
    def score_breakdown(self) -> str:
        parts = [f"{k}={v:.3f}" for k, v in self.explanation.items()]
        return " + ".join(parts) if parts else "no breakdown"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item.id,
            "title": self.item.title,
            "score": round(self.score, 4),
            "rank": self.rank,
            "explanation": {k: round(v, 4) for k, v in self.explanation.items()},
            "retrieval_time_ms": round(self.retrieval_time_ms, 2),
        }


@dataclass
class RetrievalResponse:
    """Aggregated response from a retrieval operation."""

    query: str = ""
    results: List[RetrievalResult] = field(default_factory=list)
    total_candidates: int = 0
    retrieval_time_ms: float = 0.0
    strategy: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.results)

    @property
    def top_result(self) -> Optional[RetrievalResult]:
        return self.results[0] if self.results else None

    def __iter__(self) -> Iterator[RetrievalResult]:
        return iter(self.results)

    def __len__(self) -> int:
        return len(self.results)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "count": self.count,
            "total_candidates": self.total_candidates,
            "retrieval_time_ms": round(self.retrieval_time_ms, 2),
            "strategy": self.strategy,
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# Retrieval Configuration
# ---------------------------------------------------------------------------

@dataclass
class RetrievalConfig:
    """Configuration for knowledge retrieval."""

    max_results: int = 20
    min_score: float = 0.0
    min_confidence: float = 0.0
    status_filter: Optional[KnowledgeStatus] = KnowledgeStatus.ACTIVE
    type_filter: Optional[KnowledgeType] = None
    source_filter: Optional[str] = None
    tag_filter: Optional[List[str]] = None
    diversity_weight: float = 0.3      # 0.0 = no diversity, 1.0 = max diversity
    recency_weight: float = 0.1
    confidence_weight: float = 0.1
    popularity_weight: float = 0.05
    keyword_weight: float = 0.5
    semantic_weight: float = 0.5
    context_window: int = 5            # Previous queries to consider
    boost_recent_days: int = 30        # Boost items updated within N days
    explain_scores: bool = True


# ---------------------------------------------------------------------------
# Abstract Retriever
# ---------------------------------------------------------------------------

class BaseRetriever:
    """Abstract base class for knowledge retrievers."""

    def __init__(
        self,
        store: BaseKnowledgeStore,
        indexer: KnowledgeIndexer,
        config: Optional[RetrievalConfig] = None,
    ) -> None:
        self._store = store
        self._indexer = indexer
        self._config = config or RetrievalConfig()
        self._query_history: List[str] = []

    @property
    def config(self) -> RetrievalConfig:
        return self._config

    def retrieve(
        self, query: str, *, context: Optional[Dict[str, Any]] = None
    ) -> RetrievalResponse:
        """Execute a retrieval query."""
        raise NotImplementedError

    def _apply_filters(
        self, candidates: List[KnowledgeItem]
    ) -> List[KnowledgeItem]:
        """Apply configured filters to candidate items."""
        filtered = []
        for item in candidates:
            if self._config.status_filter and item.status != self._config.status_filter:
                continue
            if self._config.type_filter and item.knowledge_type != self._config.type_filter:
                continue
            if (self._config.source_filter and
                    item.metadata.source != self._config.source_filter):
                continue
            if self._config.tag_filter:
                item_tags = {t.lower() for t in item.metadata.tags}
                if not any(t.lower() in item_tags for t in self._config.tag_filter):
                    continue
            if item.metadata.confidence < self._config.min_confidence:
                continue
            filtered.append(item)
        return filtered

    def _record_query(self, query: str) -> None:
        """Track recent queries for contextual awareness."""
        self._query_history.append(query)
        if len(self._query_history) > self._config.context_window:
            self._query_history = self._query_history[-self._config.context_window:]

    def _compute_recency_score(self, item: KnowledgeItem) -> float:
        """Score based on how recently the item was updated."""
        if self._config.boost_recent_days <= 0:
            return 0.0
        updated = item.metadata.updated_at
        now = datetime.now(timezone.utc)
        age_days = (now - updated).total_seconds() / 86400
        if age_days > self._config.boost_recent_days:
            return 0.0
        return 1.0 - (age_days / self._config.boost_recent_days)

    def _compute_confidence_score(self, item: KnowledgeItem) -> float:
        """Score based on item confidence."""
        return item.metadata.confidence

    def _compute_popularity_score(self, item: KnowledgeItem) -> float:
        """Score based on access frequency (log-scaled)."""
        access = item.metadata.access_count
        if access <= 0:
            return 0.0
        return min(1.0, math.log1p(access) / 10.0)


# ---------------------------------------------------------------------------
# Keyword Retriever
# ---------------------------------------------------------------------------

class KeywordRetriever(BaseRetriever):
    """
    Full-text keyword-based retrieval using the inverted index.

    Uses TF-IDF scoring from the FullTextIndex with configurable
    boosting from metadata signals.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        indexer: KnowledgeIndexer,
        config: Optional[RetrievalConfig] = None,
    ) -> None:
        super().__init__(store, indexer, config)
        self._strategy = "keyword"

    def retrieve(
        self, query: str, *, context: Optional[Dict[str, Any]] = None
    ) -> RetrievalResponse:
        start = time.monotonic()
        self._record_query(query)

        # Get candidates from full-text index
        ft_results = self._indexer.full_text.search(
            query, max_results=self._config.max_results * 3
        )

        # Fetch items from store
        candidates: List[Tuple[KnowledgeItem, float]] = []
        for item_id, ft_score in ft_results:
            item = self._store.get(item_id)
            if item is not None:
                candidates.append((item, ft_score))

        # Apply filters
        candidates = [
            (item, score) for item, score in candidates
            if self._item_passes_filter(item)
        ]

        # Compute composite scores
        results: List[RetrievalResult] = []
        for item, ft_score in candidates:
            explanation: Dict[str, float] = {}
            composite = 0.0

            # Keyword relevance
            kw_score = ft_score
            explanation["keyword"] = kw_score
            composite += kw_score * self._config.keyword_weight

            # Recency boost
            recency = self._compute_recency_score(item)
            explanation["recency"] = recency
            composite += recency * self._config.recency_weight

            # Confidence boost
            conf = self._compute_confidence_score(item)
            explanation["confidence"] = conf
            composite += conf * self._config.confidence_weight

            # Popularity boost
            pop = self._compute_popularity_score(item)
            explanation["popularity"] = pop
            composite += pop * self._config.popularity_weight

            results.append(RetrievalResult(
                item=item,
                score=composite,
                explanation=explanation,
                retrieval_time_ms=(time.monotonic() - start) * 1000,
            ))

        # Sort by score
        results.sort(key=lambda r: r.score, reverse=True)

        # Assign ranks
        for i, result in enumerate(results):
            result.rank = i + 1

        elapsed = (time.monotonic() - start) * 1000
        return RetrievalResponse(
            query=query,
            results=results[:self._config.max_results],
            total_candidates=len(candidates),
            retrieval_time_ms=elapsed,
            strategy=self._strategy,
        )

    def _item_passes_filter(self, item: KnowledgeItem) -> bool:
        if self._config.status_filter and item.status != self._config.status_filter:
            return False
        if self._config.type_filter and item.knowledge_type != self._config.type_filter:
            return False
        if item.metadata.confidence < self._config.min_confidence:
            return False
        return True


# ---------------------------------------------------------------------------
# Semantic Retriever
# ---------------------------------------------------------------------------

class SemanticRetriever(BaseRetriever):
    """
    Semantic retrieval using embedding similarity.

    Computes query embedding and finds nearest neighbors in the
    semantic index. Requires the semantic index to be pre-built.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        indexer: KnowledgeIndexer,
        config: Optional[RetrievalConfig] = None,
        *,
        embed_fn: Optional[Callable[[str], List[float]]] = None,
    ) -> None:
        super().__init__(store, indexer, config)
        self._strategy = "semantic"
        self._embed_fn = embed_fn or indexer.semantic.compute_embedding

    def retrieve(
        self, query: str, *, context: Optional[Dict[str, Any]] = None
    ) -> RetrievalResponse:
        start = time.monotonic()
        self._record_query(query)

        # Compute query embedding
        query_embedding = self._embed_fn(query)

        # Find nearest neighbors
        nn_results = self._indexer.semantic.search(
            query_embedding,
            max_results=self._config.max_results * 3,
        )

        # Fetch items and compute scores
        results: List[RetrievalResult] = []
        for item_id, similarity in nn_results:
            item = self._store.get(item_id)
            if item is None:
                continue
            if not self._item_passes_filter(item):
                continue

            explanation: Dict[str, float] = {}
            composite = 0.0

            # Semantic similarity
            explanation["semantic"] = similarity
            composite += similarity * self._config.semantic_weight

            # Metadata boosts
            recency = self._compute_recency_score(item)
            explanation["recency"] = recency
            composite += recency * self._config.recency_weight

            conf = self._compute_confidence_score(item)
            explanation["confidence"] = conf
            composite += conf * self._config.confidence_weight

            results.append(RetrievalResult(
                item=item,
                score=composite,
                explanation=explanation,
                retrieval_time_ms=(time.monotonic() - start) * 1000,
            ))

        results.sort(key=lambda r: r.score, reverse=True)
        for i, result in enumerate(results):
            result.rank = i + 1

        elapsed = (time.monotonic() - start) * 1000
        return RetrievalResponse(
            query=query,
            results=results[:self._config.max_results],
            total_candidates=len(nn_results),
            retrieval_time_ms=elapsed,
            strategy=self._strategy,
        )

    def _item_passes_filter(self, item: KnowledgeItem) -> bool:
        if self._config.status_filter and item.status != self._config.status_filter:
            return False
        if self._config.type_filter and item.knowledge_type != self._config.type_filter:
            return False
        if item.metadata.confidence < self._config.min_confidence:
            return False
        return True


# ---------------------------------------------------------------------------
# Hybrid Retriever
# ---------------------------------------------------------------------------

class HybridRetriever(BaseRetriever):
    """
    Combines keyword and semantic retrieval with weighted fusion.

    Runs both retrieval strategies in parallel (conceptually),
    then merges results using Reciprocal Rank Fusion (RRF) or
    weighted score combination.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        indexer: KnowledgeIndexer,
        config: Optional[RetrievalConfig] = None,
        *,
        keyword_retriever: Optional[KeywordRetriever] = None,
        semantic_retriever: Optional[SemanticRetriever] = None,
        fusion_method: str = "rrf",  # "rrf" or "weighted"
        rrf_k: int = 60,
    ) -> None:
        super().__init__(store, indexer, config)
        self._strategy = "hybrid"
        self._fusion_method = fusion_method
        self._rrf_k = rrf_k

        self._kw_retriever = keyword_retriever or KeywordRetriever(store, indexer, config)
        self._sem_retriever = semantic_retriever or SemanticRetriever(store, indexer, config)

    def retrieve(
        self, query: str, *, context: Optional[Dict[str, Any]] = None
    ) -> RetrievalResponse:
        start = time.monotonic()
        self._record_query(query)

        # Run both retrievers
        kw_response = self._kw_retriever.retrieve(query, context=context)
        sem_response = self._sem_retriever.retrieve(query, context=context)

        # Merge results
        if self._fusion_method == "rrf":
            merged = self._rrf_merge(kw_response, sem_response)
        else:
            merged = self._weighted_merge(kw_response, sem_response)

        # Apply diversity
        merged = self._apply_diversity(merged)

        elapsed = (time.monotonic() - start) * 1000
        return RetrievalResponse(
            query=query,
            results=merged[:self._config.max_results],
            total_candidates=kw_response.total_candidates + sem_response.total_candidates,
            retrieval_time_ms=elapsed,
            strategy=self._strategy,
            metadata={
                "fusion_method": self._fusion_method,
                "keyword_count": kw_response.count,
                "semantic_count": sem_response.count,
            },
        )

    def _rrf_merge(
        self,
        kw: RetrievalResponse,
        sem: RetrievalResponse,
    ) -> List[RetrievalResult]:
        """Reciprocal Rank Fusion of two result sets."""
        rrf_scores: Dict[str, float] = defaultdict(float)
        item_map: Dict[str, KnowledgeItem] = {}
        explanation_map: Dict[str, Dict[str, float]] = defaultdict(dict)

        # Add keyword results
        for result in kw.results:
            rrf_scores[result.item.id] += 1.0 / (self._rrf_k + result.rank)
            item_map[result.item.id] = result.item
            explanation_map[result.item.id]["keyword_rrf"] = 1.0 / (self._rrf_k + result.rank)
            explanation_map[result.item.id].update(result.explanation)

        # Add semantic results
        for result in sem.results:
            rrf_scores[result.item.id] += 1.0 / (self._rrf_k + result.rank)
            item_map[result.item.id] = result.item
            explanation_map[result.item.id]["semantic_rrf"] = 1.0 / (self._rrf_k + result.rank)
            for k, v in result.explanation.items():
                if k not in explanation_map[result.item.id]:
                    explanation_map[result.item.id][k] = v

        # Build results
        sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
        results: List[RetrievalResult] = []
        for i, item_id in enumerate(sorted_ids):
            results.append(RetrievalResult(
                item=item_map[item_id],
                score=rrf_scores[item_id],
                explanation=explanation_map[item_id],
                rank=i + 1,
            ))

        return results

    def _weighted_merge(
        self,
        kw: RetrievalResponse,
        sem: RetrievalResponse,
    ) -> List[RetrievalResult]:
        """Weighted score combination of two result sets."""
        scores: Dict[str, float] = defaultdict(float)
        item_map: Dict[str, KnowledgeItem] = {}
        explanation_map: Dict[str, Dict[str, float]] = defaultdict(dict)

        kw_weight = self._config.keyword_weight
        sem_weight = self._config.semantic_weight
        total_weight = kw_weight + sem_weight

        # Normalize weights
        kw_norm = kw_weight / total_weight if total_weight > 0 else 0.5
        sem_norm = sem_weight / total_weight if total_weight > 0 else 0.5

        for result in kw.results:
            scores[result.item.id] += result.score * kw_norm
            item_map[result.item.id] = result.item
            explanation_map[result.item.id]["keyword"] = result.score * kw_norm

        for result in sem.results:
            scores[result.item.id] += result.score * sem_norm
            item_map[result.item.id] = result.item
            explanation_map[result.item.id]["semantic"] = result.score * sem_norm

        sorted_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
        results: List[RetrievalResult] = []
        for i, item_id in enumerate(sorted_ids):
            results.append(RetrievalResult(
                item=item_map[item_id],
                score=scores[item_id],
                explanation=explanation_map[item_id],
                rank=i + 1,
            ))

        return results

    def _apply_diversity(
        self, results: List[RetrievalResult]
    ) -> List[RetrievalResult]:
        """
        Enforce diversity by penalizing items of the same type or source.

        Uses a simple Maximal Marginal Relevance (MMR) approximation.
        """
        if self._config.diversity_weight <= 0 or len(results) <= 1:
            return results

        selected: List[RetrievalResult] = [results[0]]
        remaining = list(results[1:])
        seen_types: Set[str] = {str(results[0].item.knowledge_type)}
        seen_sources: Set[str] = {results[0].item.metadata.source}

        while remaining and len(selected) < self._config.max_results:
            best_idx = 0
            best_score = -1.0

            for i, candidate in enumerate(remaining):
                # Diversity penalty
                type_seen = str(candidate.item.knowledge_type) in seen_types
                source_seen = candidate.item.metadata.source in seen_sources
                penalty = 0.0
                if type_seen:
                    penalty += 0.15
                if source_seen:
                    penalty += 0.10

                adjusted = candidate.score * (1.0 - self._config.diversity_weight * penalty)
                if adjusted > best_score:
                    best_score = adjusted
                    best_idx = i

            chosen = remaining.pop(best_idx)
            chosen.score = best_score
            selected.append(chosen)
            seen_types.add(str(chosen.item.knowledge_type))
            seen_sources.add(chosen.item.metadata.source)

        return selected


# ---------------------------------------------------------------------------
# Contextual Retriever
# ---------------------------------------------------------------------------

class ContextualRetriever(BaseRetriever):
    """
    Retrieval with conversation/session context awareness.

    Expands the query with context from recent interactions to improve
    relevance for follow-up questions and multi-turn conversations.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        indexer: KnowledgeIndexer,
        config: Optional[RetrievalConfig] = None,
        *,
        base_retriever: Optional[BaseRetriever] = None,
    ) -> None:
        super().__init__(store, indexer, config)
        self._strategy = "contextual"
        self._base_retriever = base_retriever or HybridRetriever(store, indexer, config)
        self._context_cache: Dict[str, List[str]] = {}
        self._entity_cache: Dict[str, Set[str]] = {}

    def retrieve(
        self, query: str, *, context: Optional[Dict[str, Any]] = None
    ) -> RetrievalResponse:
        start = time.monotonic()
        self._record_query(query)

        # Build expanded query with context
        expanded_query = self._expand_query(query, context)

        # Retrieve with expanded query
        response = self._base_retriever.retrieve(expanded_query, context=context)

        # Post-process: boost items related to context
        if context:
            response = self._apply_context_boost(response, context)

        response.strategy = self._strategy
        response.metadata["expanded_query"] = expanded_query
        response.metadata["original_query"] = query
        response.retrieval_time_ms = (time.monotonic() - start) * 1000

        return response

    def _expand_query(
        self, query: str, context: Optional[Dict[str, Any]]
    ) -> str:
        """Expand query with contextual terms."""
        if not context:
            return query

        expansion_terms: List[str] = []

        # Add recent query terms
        recent_queries = context.get("recent_queries", [])
        if recent_queries:
            for rq in recent_queries[-3:]:
                tokens = tokenize(rq)
                expansion_terms.extend(tokens[:3])

        # Add mentioned entities
        entities = context.get("entities", [])
        if entities:
            expansion_terms.extend(entities[:5])

        # Add active topic
        topic = context.get("topic", "")
        if topic:
            expansion_terms.extend(tokenize(topic)[:3])

        if expansion_terms:
            # Deduplicate while preserving order
            seen = set()
            unique_terms = []
            for t in expansion_terms:
                if t not in seen:
                    seen.add(t)
                    unique_terms.append(t)
            return f"{query} {' '.join(unique_terms)}"

        return query

    def _apply_context_boost(
        self,
        response: RetrievalResponse,
        context: Dict[str, Any],
    ) -> RetrievalResponse:
        """Boost results that are related to the context."""
        context_items = set(context.get("related_item_ids", []))
        if not context_items:
            return response

        for result in response.results:
            if result.item.id in context_items:
                boost = 0.2
                result.score += boost
                result.explanation["context_boost"] = boost

        # Re-sort by updated scores
        response.results.sort(key=lambda r: r.score, reverse=True)
        for i, result in enumerate(response.results):
            result.rank = i + 1

        return response


# ---------------------------------------------------------------------------
# Result Reranker
# ---------------------------------------------------------------------------

class ResultReranker:
    """
    Post-retrieval reranking using cross-encoder or LLM-based scoring.

    Takes initial retrieval results and reorders them using a more
    expensive but accurate scoring function.
    """

    def __init__(
        self,
        *,
        score_fn: Optional[Callable[[str, str], float]] = None,
        max_rerank: int = 50,
    ) -> None:
        self._score_fn = score_fn
        self._max_rerank = max_rerank

    def rerank(
        self,
        query: str,
        results: List[RetrievalResult],
    ) -> List[RetrievalResult]:
        """Rerank results using the configured scoring function."""
        if not results:
            return results

        to_rerank = results[:self._max_rerank]
        remainder = results[self._max_rerank:]

        if self._score_fn is None:
            return results

        scored: List[Tuple[float, RetrievalResult]] = []
        for result in to_rerank:
            try:
                cross_score = self._score_fn(query, result.item.content)
                result.explanation["rerank"] = cross_score
                # Combine original and rerank scores
                combined = 0.3 * result.score + 0.7 * cross_score
                scored.append((combined, result))
            except Exception as exc:
                logger.warning("Rerank failed for item %s: %s", result.item.id, exc)
                scored.append((result.score, result))

        scored.sort(key=lambda x: x[0], reverse=True)

        reranked: List[RetrievalResult] = []
        for i, (score, result) in enumerate(scored):
            result.score = score
            result.rank = i + 1
            reranked.append(result)

        # Append remainder with updated ranks
        for result in remainder:
            result.rank = len(reranked) + 1
            reranked.append(result)

        return reranked


# ---------------------------------------------------------------------------
# Retrieval Pipeline
# ---------------------------------------------------------------------------

class RetrievalPipeline:
    """
    End-to-end retrieval pipeline: retrieve → filter → rerank → diversify.

    Chains together retrieval, post-processing, and ranking stages
    into a configurable pipeline.
    """

    def __init__(
        self,
        retriever: BaseRetriever,
        *,
        reranker: Optional[ResultReranker] = None,
        post_filters: Optional[List[Callable[[RetrievalResult], bool]]] = None,
    ) -> None:
        self._retriever = retriever
        self._reranker = reranker
        self._post_filters = post_filters or []

    def execute(
        self,
        query: str,
        *,
        context: Optional[Dict[str, Any]] = None,
        max_results: Optional[int] = None,
    ) -> RetrievalResponse:
        """Execute the full retrieval pipeline."""
        start = time.monotonic()

        # Stage 1: Retrieve
        response = self._retriever.retrieve(query, context=context)

        # Stage 2: Post-filter
        if self._post_filters:
            filtered = []
            for result in response.results:
                passed = all(f(result) for f in self._post_filters)
                if passed:
                    filtered.append(result)
            response.results = filtered

        # Stage 3: Rerank
        if self._reranker:
            response.results = self._reranker.rerank(query, response.results)

        # Stage 4: Limit
        if max_results is not None:
            response.results = response.results[:max_results]

        # Update ranks
        for i, result in enumerate(response.results):
            result.rank = i + 1

        response.retrieval_time_ms = (time.monotonic() - start) * 1000
        return response


# ---------------------------------------------------------------------------
# Convenience Factory
# ---------------------------------------------------------------------------

def create_retriever(
    store: BaseKnowledgeStore,
    indexer: KnowledgeIndexer,
    *,
    strategy: str = "hybrid",
    config: Optional[RetrievalConfig] = None,
    embed_fn: Optional[Callable[[str], List[float]]] = None,
) -> BaseRetriever:
    """
    Factory function to create a configured retriever.

    Strategies: 'keyword', 'semantic', 'hybrid', 'contextual'
    """
    cfg = config or RetrievalConfig()

    if strategy == "keyword":
        return KeywordRetriever(store, indexer, cfg)
    elif strategy == "semantic":
        return SemanticRetriever(store, indexer, cfg, embed_fn=embed_fn)
    elif strategy == "hybrid":
        return HybridRetriever(store, indexer, cfg)
    elif strategy == "contextual":
        base = HybridRetriever(store, indexer, cfg)
        return ContextualRetriever(store, indexer, cfg, base_retriever=base)
    else:
        raise ValueError(f"Unknown retrieval strategy: {strategy}")
