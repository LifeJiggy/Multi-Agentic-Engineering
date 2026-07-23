"""
Multi-Source Retriever for Multi-Agent Engineering System.

Combines retrieval results from multiple knowledge sources (vector stores,
document databases, APIs, caches) with cross-source deduplication, weighted
score fusion, and reranking.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class SourceType(Enum):
    """Types of retrieval sources."""
    VECTOR_STORE = auto()
    DOCUMENT_DB = auto()
    API = auto()
    CACHE = auto()
    SEARCH_ENGINE = auto()
    GRAPH_DB = auto()


class FusionMethod(Enum):
    """Score fusion methods for combining multi-source results."""
    LINEAR_WEIGHTED = auto()
    RECIPROCAL_RANK = auto()
    CONVEX_COMBINATION = auto()
    MAX_SCORE = auto()
    NORMALIZED_LINEAR = auto()


class DeduplicationStrategy(Enum):
    """Strategy for deduplicating results across sources."""
    EXACT_MATCH = auto()
    JACCARD_SIMILARITY = auto()
    SEMANTIC_SIMILARITY = auto()
    CONTENT_HASH = auto()
    NGRAM_OVERLAP = auto()


class RetrievalStatus(Enum):
    """Status of a retrieval operation."""
    SUCCESS = auto()
    PARTIAL = auto()
    FAILED = auto()
    TIMEOUT = auto()


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RetrievalSource:
    """Configuration for a single retrieval source."""
    source_id: str
    name: str
    source_type: SourceType
    weight: float = 1.0
    enabled: bool = True
    timeout_seconds: float = 5.0
    max_results: int = 20
    config: Dict[str, Any] = field(default_factory=dict)
    retrieve_fn: Optional[Callable[..., List["RawResult"]]] = None


@dataclass
class RawResult:
    """A raw result from a single source before fusion."""
    content: str
    source_id: str
    doc_id: str = ""
    chunk_id: str = ""
    score: float = 0.0
    rank: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None
    content_hash: str = ""

    def __post_init__(self) -> None:
        if not self.content_hash:
            self.content_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        normalized = re.sub(r"\s+", " ", self.content.strip().lower())
        return hashlib.md5(normalized.encode()).hexdigest()[:16]


@dataclass
class RetrievedResult:
    """A fused, deduplicated result from multi-source retrieval."""
    content: str
    score: float
    source_id: str
    doc_id: str = ""
    chunk_id: str = ""
    rank: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    sources: List[str] = field(default_factory=list)
    semantic_score: float = 0.0
    keyword_score: float = 0.0
    combined_score: float = 0.0
    fusion_scores: Dict[str, float] = field(default_factory=dict)
    embedding: Optional[List[float]] = None


@dataclass
class RetrievalConfig:
    """Configuration for multi-source retrieval."""
    top_k: int = 20
    final_k: int = 5
    similarity_threshold: float = 0.3
    fusion_method: FusionMethod = FusionMethod.LINEAR_WEIGHTED
    dedup_strategy: DeduplicationStrategy = DeduplicationStrategy.CONTENT_HASH
    dedup_threshold: float = 0.85
    enable_reranking: bool = True
    rerank_top_k: int = 10
    enable_metadata_filter: bool = False
    metadata_filters: Dict[str, Any] = field(default_factory=dict)
    max_concurrent_sources: int = 8
    score_threshold: float = 0.1
    aggregate_scores: bool = True


@dataclass
class SourceResult:
    """Result from querying a single source."""
    source_id: str
    status: RetrievalStatus
    results: List[RawResult] = field(default_factory=list)
    latency_ms: float = 0.0
    error: str = ""
    items_count: int = 0


@dataclass
class RetrievalMetrics:
    """Metrics for a multi-source retrieval operation."""
    total_sources_queried: int = 0
    sources_succeeded: int = 0
    sources_failed: int = 0
    total_raw_results: int = 0
    results_after_dedup: int = 0
    results_after_rerank: int = 0
    total_latency_ms: float = 0.0
    per_source_latency: Dict[str, float] = field(default_factory=dict)


@dataclass
class RetrievalResult:
    """Final result from multi-source retrieval."""
    results: List[RetrievedResult]
    metrics: RetrievalMetrics
    query: str
    config: RetrievalConfig


# ---------------------------------------------------------------------------
# Score Fusion
# ---------------------------------------------------------------------------

class ScoreFusion:
    """Fuses scores from multiple sources into a unified ranking."""

    def __init__(self, method: FusionMethod = FusionMethod.LINEAR_WEIGHTED) -> None:
        self.method = method

    def fuse(
        self,
        source_results: List[SourceResult],
        source_weights: Dict[str, float],
    ) -> List[RetrievedResult]:
        """Fuse results from multiple sources into unified results."""
        all_raw: List[RawResult] = []
        for sr in source_results:
            if sr.status == RetrievalStatus.SUCCESS:
                all_raw.extend(sr.results)

        if not all_raw:
            return []

        if self.method == FusionMethod.LINEAR_WEIGHTED:
            return self._linear_weighted_fusion(all_raw, source_weights)
        elif self.method == FusionMethod.RECIPROCAL_RANK:
            return self._reciprocal_rank_fusion(all_raw, source_weights)
        elif self.method == FusionMethod.CONVEX_COMBINATION:
            return self._convex_combination_fusion(all_raw, source_weights)
        elif self.method == FusionMethod.MAX_SCORE:
            return self._max_score_fusion(all_raw, source_weights)
        elif self.method == FusionMethod.NORMALIZED_LINEAR:
            return self._normalized_linear_fusion(all_raw, source_weights)
        return self._linear_weighted_fusion(all_raw, source_weights)

    def _linear_weighted_fusion(
        self,
        results: List[RawResult],
        weights: Dict[str, float],
    ) -> List[RetrievedResult]:
        grouped: Dict[str, List[RawResult]] = defaultdict(list)
        for r in results:
            grouped[r.content_hash].append(r)

        fused: List[RetrievedResult] = []
        for content_hash, items in grouped.items():
            weighted_score = 0.0
            total_weight = 0.0
            sources = []
            best = items[0]

            for item in items:
                w = weights.get(item.source_id, 1.0)
                weighted_score += item.score * w
                total_weight += w
                sources.append(item.source_id)
                if item.score > best.score:
                    best = item

            final_score = weighted_score / max(total_weight, 0.001)
            fused.append(RetrievedResult(
                content=best.content,
                score=final_score,
                source_id=best.source_id,
                doc_id=best.doc_id,
                chunk_id=best.chunk_id,
                metadata=best.metadata,
                sources=list(set(sources)),
                semantic_score=best.score,
                combined_score=final_score,
                embedding=best.embedding,
            ))

        fused.sort(key=lambda r: r.score, reverse=True)
        return fused

    def _reciprocal_rank_fusion(
        self,
        results: List[RawResult],
        weights: Dict[str, float],
        k: int = 60,
    ) -> List[RetrievedResult]:
        grouped: Dict[str, List[Tuple[RawResult, int]]] = defaultdict(list)
        for r in results:
            grouped[r.content_hash].append((r, r.rank if r.rank > 0 else 1))

        fused: List[RetrievedResult] = []
        for content_hash, items in grouped.items():
            rrf_score = 0.0
            sources = []
            best = items[0][0]

            for item, rank in items:
                w = weights.get(item.source_id, 1.0)
                rrf_score += w * (1.0 / (k + rank))
                sources.append(item.source_id)

            fused.append(RetrievedResult(
                content=best.content,
                score=rrf_score,
                source_id=best.source_id,
                doc_id=best.doc_id,
                chunk_id=best.chunk_id,
                metadata=best.metadata,
                sources=list(set(sources)),
                combined_score=rrf_score,
                embedding=best.embedding,
            ))

        fused.sort(key=lambda r: r.score, reverse=True)
        return fused

    def _convex_combination_fusion(
        self,
        results: List[RawResult],
        weights: Dict[str, float],
    ) -> List[RetrievedResult]:
        grouped: Dict[str, List[RawResult]] = defaultdict(list)
        for r in results:
            grouped[r.content_hash].append(r)

        source_ids = list(set(r.source_id for r in results))
        n_sources = max(len(source_ids), 1)

        fused: List[RetrievedResult] = []
        for content_hash, items in grouped.items():
            source_scores: Dict[str, float] = {}
            for item in items:
                source_scores[item.source_id] = max(
                    source_scores.get(item.source_id, 0.0), item.score
                )

            alpha = 1.0 / n_sources
            convex_score = sum(
                alpha * source_scores.get(sid, 0.0) for sid in source_ids
            )

            best = max(items, key=lambda x: x.score)
            sources = [i.source_id for i in items]

            fused.append(RetrievedResult(
                content=best.content,
                score=convex_score,
                source_id=best.source_id,
                doc_id=best.doc_id,
                chunk_id=best.chunk_id,
                metadata=best.metadata,
                sources=list(set(sources)),
                combined_score=convex_score,
                fusion_scores=source_scores,
                embedding=best.embedding,
            ))

        fused.sort(key=lambda r: r.score, reverse=True)
        return fused

    def _max_score_fusion(
        self,
        results: List[RawResult],
        weights: Dict[str, float],
    ) -> List[RetrievedResult]:
        grouped: Dict[str, List[RawResult]] = defaultdict(list)
        for r in results:
            grouped[r.content_hash].append(r)

        fused: List[RetrievedResult] = []
        for content_hash, items in grouped.items():
            best = max(items, key=lambda x: x.score)
            w = weights.get(best.source_id, 1.0)
            weighted_best = best.score * w
            sources = [i.source_id for i in items]

            fused.append(RetrievedResult(
                content=best.content,
                score=weighted_best,
                source_id=best.source_id,
                doc_id=best.doc_id,
                chunk_id=best.chunk_id,
                metadata=best.metadata,
                sources=list(set(sources)),
                combined_score=weighted_best,
                embedding=best.embedding,
            ))

        fused.sort(key=lambda r: r.score, reverse=True)
        return fused

    def _normalized_linear_fusion(
        self,
        results: List[RawResult],
        weights: Dict[str, float],
    ) -> List[RetrievedResult]:
        source_max: Dict[str, float] = {}
        for r in results:
            source_max[r.source_id] = max(
                source_max.get(r.source_id, 0.0), r.score
            )

        normalized: List[RawResult] = []
        for r in results:
            max_s = source_max.get(r.source_id, 1.0)
            norm_score = r.score / max_s if max_s > 0 else 0.0
            normalized.append(RawResult(
                content=r.content,
                source_id=r.source_id,
                doc_id=r.doc_id,
                chunk_id=r.chunk_id,
                score=norm_score,
                rank=r.rank,
                metadata=r.metadata,
                embedding=r.embedding,
                content_hash=r.content_hash,
            ))

        return self._linear_weighted_fusion(normalized, weights)


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

class ResultDeduplicator:
    """Deduplicates results across multiple retrieval sources."""

    def __init__(
        self,
        strategy: DeduplicationStrategy = DeduplicationStrategy.CONTENT_HASH,
        threshold: float = 0.85,
    ) -> None:
        self.strategy = strategy
        self.threshold = threshold

    def deduplicate(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        """Remove duplicate results, keeping the highest-scored version."""
        if not results:
            return []

        if self.strategy == DeduplicationStrategy.EXACT_MATCH:
            return self._exact_dedup(results)
        elif self.strategy == DeduplicationStrategy.CONTENT_HASH:
            return self._hash_dedup(results)
        elif self.strategy == DeduplicationStrategy.JACCARD_SIMILARITY:
            return self._jaccard_dedup(results)
        elif self.strategy == DeduplicationStrategy.NGRAM_OVERLAP:
            return self._ngram_dedup(results)
        return self._hash_dedup(results)

    def _hash_dedup(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        seen: Dict[str, RetrievedResult] = {}
        for r in results:
            h = hashlib.md5(re.sub(r"\s+", " ", r.content.strip().lower()).encode()).hexdigest()[:16]
            if h not in seen or r.score > seen[h].score:
                if h in seen:
                    merged_sources = list(set(seen[h].sources + r.sources))
                    r.sources = merged_sources
                seen[h] = r
        deduped = list(seen.values())
        deduped.sort(key=lambda x: x.score, reverse=True)
        return deduped

    def _exact_dedup(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        seen: Set[str] = set()
        deduped: List[RetrievedResult] = []
        for r in results:
            if r.content not in seen:
                seen.add(r.content)
                deduped.append(r)
        return deduped

    def _jaccard_dedup(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        kept: List[RetrievedResult] = []
        for r in results:
            is_dup = False
            for existing in kept:
                sim = self._jaccard(r.content, existing.content)
                if sim >= self.threshold:
                    if r.score > existing.score:
                        idx = kept.index(existing)
                        merged_sources = list(set(existing.sources + r.sources))
                        r.sources = merged_sources
                        kept[idx] = r
                    is_dup = True
                    break
            if not is_dup:
                kept.append(r)
        return kept

    def _ngram_dedup(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        kept: List[RetrievedResult] = []
        for r in results:
            r_ngrams = self._get_ngrams(r.content, 3)
            is_dup = False
            for existing in kept:
                e_ngrams = self._get_ngrams(existing.content, 3)
                if not r_ngrams or not e_ngrams:
                    continue
                overlap = len(r_ngrams & e_ngrams) / min(len(r_ngrams), len(e_ngrams))
                if overlap >= self.threshold:
                    if r.score > existing.score:
                        idx = kept.index(existing)
                        kept[idx] = r
                    is_dup = True
                    break
            if not is_dup:
                kept.append(r)
        return kept

    @staticmethod
    def _jaccard(a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        return len(words_a & words_b) / len(words_a | words_b)

    @staticmethod
    def _get_ngrams(text: str, n: int) -> Set[str]:
        words = text.lower().split()
        return {tuple(words[i:i + n]) for i in range(max(len(words) - n + 1, 1))}


# ---------------------------------------------------------------------------
# Result Reranker
# ---------------------------------------------------------------------------

class ResultReranker:
    """Reranks fused results for final ordering."""

    def __init__(self) -> None:
        self._rerank_fn: Optional[Callable[..., List[RetrievedResult]]] = None

    def set_reranker(
        self,
        fn: Callable[[str, List[RetrievedResult]], List[RetrievedResult]],
    ) -> None:
        """Set a custom reranking function."""
        self._rerank_fn = fn

    def rerank(
        self,
        query: str,
        results: List[RetrievedResult],
        top_k: int = 10,
    ) -> List[RetrievedResult]:
        """Rerank results using the configured reranker."""
        if not results:
            return []

        candidates = results[:top_k * 2]

        if self._rerank_fn:
            try:
                reranked = self._rerank_fn(query, candidates)
                return reranked[:top_k]
            except Exception as exc:
                logger.warning("Custom reranker failed: %s, falling back to default", exc)

        return self._default_rerank(query, candidates, top_k)

    def _default_rerank(
        self,
        query: str,
        results: List[RetrievedResult],
        top_k: int,
    ) -> List[RetrievedResult]:
        """Default reranking using term overlap and score boosting."""
        query_terms = set(query.lower().split())
        for r in results:
            content_terms = set(r.content.lower().split())
            overlap = len(query_terms & content_terms)
            coverage = overlap / max(len(query_terms), 1)
            source_boost = 0.05 * len(r.sources)
            r.combined_score = r.score * 0.7 + coverage * 0.25 + source_boost * 0.05

        results.sort(key=lambda x: x.combined_score, reverse=True)
        return results[:top_k]


# ---------------------------------------------------------------------------
# MultiSourceRetriever
# ---------------------------------------------------------------------------

class MultiSourceRetriever:
    """Retrieves and fuses results from multiple knowledge sources.

    Orchestrates parallel querying of sources, cross-source deduplication,
    score fusion, and optional reranking.
    """

    def __init__(
        self,
        sources: Optional[List[RetrievalSource]] = None,
        config: Optional[RetrievalConfig] = None,
    ) -> None:
        self.sources: Dict[str, RetrievalSource] = {}
        self.config = config or RetrievalConfig()
        self._fusion = ScoreFusion(self.config.fusion_method)
        self._deduplicator = ResultDeduplicator(
            self.config.dedup_strategy,
            self.config.dedup_threshold,
        )
        self._reranker = ResultReranker()
        self._executor = ThreadPoolExecutor(
            max_workers=self.config.max_concurrent_sources
        )

        if sources:
            for src in sources:
                self.sources[src.source_id] = src

        logger.info(
            "MultiSourceRetriever initialized: %d sources, fusion=%s, dedup=%s",
            len(self.sources),
            self.config.fusion_method.name,
            self.config.dedup_strategy.name,
        )

    def add_source(self, source: RetrievalSource) -> None:
        """Add a retrieval source."""
        self.sources[source.source_id] = source
        logger.info("Added source: %s (%s)", source.name, source.source_type.name)

    def remove_source(self, source_id: str) -> None:
        """Remove a retrieval source."""
        removed = self.sources.pop(source_id, None)
        if removed:
            logger.info("Removed source: %s", source_id)

    def set_reranker(
        self,
        fn: Callable[[str, List[RetrievedResult]], List[RetrievedResult]],
    ) -> None:
        """Set a custom reranking function."""
        self._reranker.set_reranker(fn)

    def retrieve(
        self,
        query: str,
        config: Optional[RetrievalConfig] = None,
    ) -> RetrievalResult:
        """Retrieve from all enabled sources, fuse, deduplicate, and rerank.

        Args:
            query: The search query.
            config: Optional config override for this retrieval.

        Returns:
            RetrievalResult with fused, ranked results and metrics.
        """
        cfg = config or self.config
        start = time.time()
        metrics = RetrievalMetrics()

        logger.info("Retrieving: query=%r, sources=%d", query[:50], len(self.sources))

        # Phase 1: Query all sources in parallel
        source_results = self._query_sources(query, cfg, metrics)

        # Phase 2: Fuse scores
        source_weights = {
            sid: s.weight for sid, s in self.sources.items()
        }
        fused = self._fusion.fuse(source_results, source_weights)
        metrics.total_raw_results = len(fused)
        logger.debug("After fusion: %d results", len(fused))

        # Phase 3: Deduplicate
        deduped = self._deduplicator.deduplicate(fused)
        metrics.results_after_dedup = len(deduped)
        logger.debug("After dedup: %d results", len(deduped))

        # Phase 4: Rerank
        if cfg.enable_reranking:
            reranked = self._reranker.rerank(query, deduped, cfg.rerank_top_k)
        else:
            reranked = deduped[:cfg.final_k]
        metrics.results_after_rerank = len(reranked)

        # Phase 5: Filter by score threshold
        final = [r for r in reranked if r.score >= cfg.score_threshold]
        final = final[:cfg.final_k]

        # Assign final ranks
        for i, r in enumerate(final):
            r.rank = i + 1

        elapsed = (time.time() - start) * 1000
        metrics.total_latency_ms = elapsed

        logger.info(
            "Retrieval complete: %d final results, %.1fms, %d/%d sources succeeded",
            len(final),
            elapsed,
            metrics.sources_succeeded,
            metrics.total_sources_queried,
        )

        return RetrievalResult(
            results=final,
            metrics=metrics,
            query=query,
            config=cfg,
        )

    def _query_sources(
        self,
        query: str,
        config: RetrievalConfig,
        metrics: RetrievalMetrics,
    ) -> List[SourceResult]:
        """Query all enabled sources in parallel."""
        enabled = {
            sid: src for sid, src in self.sources.items()
            if src.enabled
        }
        metrics.total_sources_queried = len(enabled)

        if not enabled:
            return []

        futures: Dict[str, Any] = {}
        for sid, src in enabled.items():
            future = self._executor.submit(
                self._query_single_source, sid, src, query, config
            )
            futures[future] = sid

        results: List[SourceResult] = []
        for future in as_completed(futures):
            sid = futures[future]
            try:
                sr = future.result(timeout=self.sources[sid].timeout_seconds + 2)
                results.append(sr)
                if sr.status == RetrievalStatus.SUCCESS:
                    metrics.sources_succeeded += 1
                else:
                    metrics.sources_failed += 1
                metrics.per_source_latency[sid] = sr.latency_ms
            except Exception as exc:
                logger.warning("Source %s failed: %s", sid, exc)
                metrics.sources_failed += 1
                results.append(SourceResult(
                    source_id=sid,
                    status=RetrievalStatus.FAILED,
                    error=str(exc),
                ))

        return results

    def _query_single_source(
        self,
        source_id: str,
        source: RetrievalSource,
        query: str,
        config: RetrievalConfig,
    ) -> SourceResult:
        """Query a single source and return results."""
        start = time.time()

        try:
            if source.retrieve_fn is not None:
                raw = source.retrieve_fn(
                    query=query,
                    top_k=config.top_k,
                    **source.config,
                )
            else:
                raw = self._default_retrieve(query, source, config)

            latency = (time.time() - start) * 1000
            for i, r in enumerate(raw):
                r.rank = i + 1
                r.source_id = source_id

            return SourceResult(
                source_id=source_id,
                status=RetrievalStatus.SUCCESS,
                results=raw,
                latency_ms=latency,
                items_count=len(raw),
            )
        except TimeoutError:
            latency = (time.time() - start) * 1000
            return SourceResult(
                source_id=source_id,
                status=RetrievalStatus.TIMEOUT,
                latency_ms=latency,
                error="Query timed out",
            )
        except Exception as exc:
            latency = (time.time() - start) * 1000
            return SourceResult(
                source_id=source_id,
                status=RetrievalStatus.FAILED,
                latency_ms=latency,
                error=str(exc),
            )

    def _default_retrieve(
        self,
        query: str,
        source: RetrievalSource,
        config: RetrievalConfig,
    ) -> List[RawResult]:
        """Default retrieval when no custom function is provided."""
        logger.debug("Using default retrieval for source %s", source.source_id)
        return []

    def deduplicate(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        """Public API: deduplicate a list of results."""
        return self._deduplicator.deduplicate(results)

    def rank(self, results: List[RetrievedResult]) -> List[RetrievedResult]:
        """Public API: rank results by combined score."""
        results.sort(key=lambda r: r.combined_score, reverse=True)
        for i, r in enumerate(results):
            r.rank = i + 1
        return results

    def get_source_info(self) -> Dict[str, Dict[str, Any]]:
        """Return information about all registered sources."""
        return {
            sid: {
                "name": s.name,
                "type": s.source_type.name,
                "weight": s.weight,
                "enabled": s.enabled,
            }
            for sid, s in self.sources.items()
        }

    def shutdown(self) -> None:
        """Shutdown the thread pool executor."""
        self._executor.shutdown(wait=False)
        logger.debug("MultiSourceRetriever executor shutdown")
