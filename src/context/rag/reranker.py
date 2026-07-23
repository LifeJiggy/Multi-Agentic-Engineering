"""
Result Reranking for RAG Pipeline.

Implements cross-encoder scoring, diversity-aware reranking, and
Maximal Marginal Relevance (MMR) for optimal result ordering.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class RerankMethod(Enum):
    """Available reranking methods."""
    CROSS_ENCODER = auto()
    MMR = auto()
    DIVERSITY = auto()
    COMBINED = auto()
    SCORE_ONLY = auto()


@dataclass
class MMRParams:
    """Parameters for Maximal Marginal Relevance."""
    lambda_param: float = 0.5
    diversity_penalty: float = 0.1
    max_candidates: int = 50
    similarity_threshold: float = 0.0


@dataclass
class RerankerConfig:
    """Configuration for the reranker."""
    method: str = "cross_encoder"
    top_k: int = 5
    mmr_lambda: float = 0.5
    diversity_weight: float = 0.3
    mmr_params: MMRParams | None = None
    score_weight_initial: float = 0.7
    score_weight_rerank: float = 0.3
    dedup_threshold: float = 0.90
    max_candidates: int = 50
    cross_encoder_model: str = ""
    device: str = "cpu"
    batch_size: int = 16

    def resolve_method(self) -> RerankMethod:
        mapping = {
            "cross_encoder": RerankMethod.CROSS_ENCODER,
            "mmr": RerankMethod.MMR,
            "diversity": RerankMethod.DIVERSITY,
            "combined": RerankMethod.COMBINED,
            "score_only": RerankMethod.SCORE_ONLY,
        }
        return mapping.get(self.method.lower(), RerankMethod.CROSS_ENCODER)


@dataclass
class RerankedItem:
    """A reranked result item."""
    content: str
    score: float
    rerank_score: float
    doc_id: str = ""
    chunk_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    original_rank: int = 0
    new_rank: int = 0
    semantic_score: float = 0.0
    diversity_score: float = 0.0
    method_used: str = ""


@dataclass
class RerankerResult:
    """Result of a reranking operation."""
    reranked_items: List[RerankedItem]
    query: str = ""
    total_candidates: int = 0
    rerank_time_ms: float = 0.0
    method_used: RerankMethod = RerankMethod.CROSS_ENCODER
    deduplication_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.reranked_items)


class TextSimilarity:
    """Text similarity computation utilities."""

    @staticmethod
    def jaccard(a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        return len(words_a & words_b) / len(words_a | words_b)

    @staticmethod
    def word_overlap(a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        return len(words_a & words_b) / min(len(words_a), len(words_b))

    @staticmethod
    def cosine(emb_a: List[float], emb_b: List[float]) -> float:
        if not emb_a or not emb_b or len(emb_a) != len(emb_b):
            return 0.0
        dot = sum(x * y for x, y in zip(emb_a, emb_b))
        norm_a = math.sqrt(sum(x * x for x in emb_a))
        norm_b = math.sqrt(sum(x * x for x in emb_b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    @staticmethod
    def shingle(text: str, k: int = 3) -> Set[str]:
        words = text.lower().split()
        if len(words) < k:
            return {" ".join(words)}
        return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}

    @classmethod
    def shingled_jaccard(cls, a: str, b: str, k: int = 3) -> float:
        shingles_a = cls.shingle(a, k)
        shingles_b = cls.shingle(b, k)
        if not shingles_a or not shingles_b:
            return 0.0
        return len(shingles_a & shingles_b) / len(shingles_a | shingles_b)


class CrossEncoderReranker:
    """Cross-encoder based reranking using similarity scoring."""

    def __init__(self, model: str = "", device: str = "cpu") -> None:
        self._model_name = model
        self._device = device
        self._model = None
        self._similarity = TextSimilarity()

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        if self._model_name:
            try:
                from sentence_transformers import CrossEncoder  # type: ignore
                self._model = CrossEncoder(self._model_name, device=self._device)
                logger.info("Loaded cross-encoder model: %s", self._model_name)
                return
            except Exception as e:
                logger.warning("Failed to load cross-encoder: %s, using fallback", e)
        self._model = "fallback"

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_k: int = 5,
    ) -> List[RerankedItem]:
        self._ensure_model()

        if self._model != "fallback":
            return self._rerank_with_model(query, candidates, top_k)
        return self._rerank_fallback(query, candidates, top_k)

    def _rerank_with_model(
        self, query: str, candidates: List[Dict[str, Any]], top_k: int
    ) -> List[RerankedItem]:
        pairs = [(query, c.get("content", "")) for c in candidates]
        try:
            scores = self._model.predict(pairs)
        except Exception as e:
            logger.warning("Cross-encoder prediction failed: %s", e)
            return self._rerank_fallback(query, candidates, top_k)

        scored: List[RerankedItem] = []
        for i, (candidate, score) in enumerate(zip(candidates, scores)):
            item = RerankedItem(
                content=candidate.get("content", ""),
                score=candidate.get("score", 0.0),
                rerank_score=float(score),
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                original_rank=i + 1,
                semantic_score=candidate.get("score", 0.0),
                method_used="cross_encoder",
            )
            scored.append(item)

        scored.sort(key=lambda x: x.rerank_score, reverse=True)
        for i, item in enumerate(scored[:top_k]):
            item.new_rank = i + 1

        return scored[:top_k]

    def _rerank_fallback(
        self, query: str, candidates: List[Dict[str, Any]], top_k: int
    ) -> List[RerankedItem]:
        scored: List[RerankedItem] = []
        query_words = set(query.lower().split())

        for i, candidate in enumerate(candidates):
            content = candidate.get("content", "")
            content_words = set(content.lower().split())

            if query_words and content_words:
                overlap = len(query_words & content_words) / len(query_words)
            else:
                overlap = 0.0

            original_score = candidate.get("score", 0.0)
            rerank_score = 0.6 * original_score + 0.4 * overlap

            item = RerankedItem(
                content=content,
                score=original_score,
                rerank_score=rerank_score,
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                original_rank=i + 1,
                semantic_score=original_score,
                method_used="fallback_similarity",
            )
            scored.append(item)

        scored.sort(key=lambda x: x.rerank_score, reverse=True)
        for i, item in enumerate(scored[:top_k]):
            item.new_rank = i + 1

        return scored[:top_k]


class MMRReranker:
    """Maximal Marginal Relevance reranker for diversity."""

    def __init__(self, params: MMRParams | None = None) -> None:
        self._params = params or MMRParams()
        self._similarity = TextSimilarity()

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_k: int = 5,
        query_embedding: List[float] | None = None,
    ) -> List[RerankedItem]:
        if not candidates:
            return []

        lambd = self._params.lambda_param

        scored_candidates: List[Tuple[int, float]] = []
        for i, c in enumerate(candidates):
            score = c.get("score", 0.0)
            scored_candidates.append((i, score))

        scored_candidates.sort(key=lambda x: x[1], reverse=True)
        scored_candidates = scored_candidates[: self._params.max_candidates]

        selected: List[int] = []
        remaining = list(range(len(scored_candidates)))

        for _ in range(min(top_k, len(scored_candidates))):
            best_idx = -1
            best_mmr_score = -float("inf")

            for idx in remaining:
                orig_idx, relevance = scored_candidates[idx]
                max_similarity = 0.0
                if selected:
                    content = candidates[orig_idx].get("content", "")
                    for sel_idx in selected:
                        sel_orig_idx, _ = scored_candidates[sel_idx]
                        sel_content = candidates[sel_orig_idx].get("content", "")
                        sim = self._similarity.jaccard(content, sel_content)
                        max_similarity = max(max_similarity, sim)

                mmr_score = lambd * relevance - (1 - lambd) * max_similarity
                if mmr_score > best_mmr_score:
                    best_mmr_score = mmr_score
                    best_idx = idx

            if best_idx >= 0:
                selected.append(best_idx)
                remaining.remove(best_idx)

        results: List[RerankedItem] = []
        for new_rank, sel_idx in enumerate(selected):
            orig_idx, relevance = scored_candidates[sel_idx]
            candidate = candidates[orig_idx]
            item = RerankedItem(
                content=candidate.get("content", ""),
                score=candidate.get("score", 0.0),
                rerank_score=relevance,
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                original_rank=orig_idx + 1,
                new_rank=new_rank + 1,
                diversity_score=1.0 - (
                    self._similarity.jaccard(
                        candidate.get("content", ""),
                        candidates[selected[new_rank - 1]].get("content", "")
                    )
                    if new_rank > 0
                    else 0.0
                ),
                method_used="mmr",
            )
            results.append(item)

        return results


class DiversityReranker:
    """Diversity-aware reranker ensuring varied results."""

    def __init__(self, diversity_weight: float = 0.3) -> None:
        self._diversity_weight = diversity_weight
        self._similarity = TextSimilarity()

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_k: int = 5,
    ) -> List[RerankedItem]:
        if not candidates:
            return []

        scored: List[Tuple[int, float]] = []
        for i, c in enumerate(candidates):
            scored.append((i, c.get("score", 0.0)))
        scored.sort(key=lambda x: x[1], reverse=True)

        selected_indices: List[int] = []
        remaining = list(range(len(scored)))

        for _ in range(min(top_k, len(scored))):
            best_score = -float("inf")
            best_remaining = -1

            for idx in remaining:
                orig_idx, relevance = scored[idx]
                diversity_penalty = 0.0
                if selected_indices:
                    content = candidates[orig_idx].get("content", "")
                    similarities = []
                    for sel_idx in selected_indices:
                        sel_content = candidates[sel_idx].get("content", "")
                        sim = self._similarity.shingled_jaccard(content, sel_content)
                        similarities.append(sim)
                    diversity_penalty = max(similarities) if similarities else 0.0

                adjusted_score = relevance * (1 - self._diversity_weight) - diversity_penalty * self._diversity_weight

                if adjusted_score > best_score:
                    best_score = adjusted_score
                    best_remaining = idx

            if best_remaining >= 0:
                selected_indices.append(best_remaining)
                remaining.remove(best_remaining)

        results: List[RerankedItem] = []
        for new_rank, sel_idx in enumerate(selected_indices):
            orig_idx, relevance = scored[sel_idx]
            candidate = candidates[orig_idx]
            item = RerankedItem(
                content=candidate.get("content", ""),
                score=candidate.get("score", 0.0),
                rerank_score=relevance,
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                original_rank=orig_idx + 1,
                new_rank=new_rank + 1,
                method_used="diversity",
            )
            results.append(item)

        return results


class Reranker:
    """
    Multi-method reranker for RAG results.

    Supports cross-encoder scoring, MMR diversity reranking, diversity-aware
    reranking, and combined approaches for optimal result ordering.
    """

    def __init__(self, config: RerankerConfig | None = None) -> None:
        self._config = config or RerankerConfig()
        self._method = self._config.resolve_method()
        self._cross_encoder = CrossEncoderReranker(
            self._config.cross_encoder_model, self._config.device
        )
        self._mmr = MMRReranker(self._config.mmr_params or MMRParams(lambda_param=self._config.mmr_lambda))
        self._diversity = DiversityReranker(self._config.diversity_weight)
        self._similarity = TextSimilarity()
        self._rerank_count = 0
        self._total_items_reranked = 0
        logger.info(
            "Reranker initialized: method=%s, top_k=%d, mmr_lambda=%.2f",
            self._method.name,
            self._config.top_k,
            self._config.mmr_lambda,
        )

    @property
    def config(self) -> RerankerConfig:
        return self._config

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_reranks": self._rerank_count,
            "total_items_reranked": self._total_items_reranked,
            "method": self._method.name,
        }

    def _deduplicate(
        self, candidates: List[Dict[str, Any]], threshold: float = 0.90
    ) -> List[Dict[str, Any]]:
        if not candidates:
            return []
        unique: List[Dict[str, Any]] = []
        seen_shingles: List[Set[str]] = []
        for candidate in candidates:
            content = candidate.get("content", "")
            shingles = self._similarity.shingle(content, 2)
            is_dup = False
            for existing_shingles in seen_shingles:
                if existing_shingles and shingles:
                    overlap = len(shingles & existing_shingles) / len(shingles | existing_shingles)
                    if overlap >= threshold:
                        is_dup = True
                        break
            if not is_dup:
                unique.append(candidate)
                seen_shingles.append(shingles)
        return unique

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_k: int | None = None,
        method: RerankMethod | None = None,
    ) -> RerankerResult:
        start = time.time()
        self._rerank_count += 1
        k = top_k or self._config.top_k
        method = method or self._method

        deduped = self._deduplicate(candidates, self._config.dedup_threshold)
        dedup_count = len(candidates) - len(deduped)
        self._total_items_reranked += len(deduped)

        if method == RerankMethod.CROSS_ENCODER:
            items = self._cross_encoder.rerank(query, deduped, k)
        elif method == RerankMethod.MMR:
            items = self._mmr.rerank(query, deduped, k)
        elif method == RerankMethod.DIVERSITY:
            items = self._diversity.rerank(query, deduped, k)
        elif method == RerankMethod.COMBINED:
            items = self._combined_rerank(query, deduped, k)
        else:
            items = self._score_only_rerank(deduped, k)

        elapsed = (time.time() - start) * 1000

        return RerankerResult(
            reranked_items=items,
            query=query,
            total_candidates=len(candidates),
            rerank_time_ms=elapsed,
            method_used=method,
            deduplication_count=dedup_count,
        )

    def _combined_rerank(
        self, query: str, candidates: List[Dict[str, Any]], top_k: int
    ) -> List[RerankedItem]:
        ce_items = self._cross_encoder.rerank(query, candidates, top_k * 2)
        mmr_items = self._mmr.rerank(query, candidates, top_k * 2)
        ce_scores = {item.content: item.rerank_score for item in ce_items}
        mmr_scores = {item.content: item.rerank_score for item in mmr_items}

        combined: List[RerankedItem] = []
        seen: Set[str] = set()
        for candidate in candidates:
            content = candidate.get("content", "")
            if content in seen:
                continue
            seen.add(content)
            ce_score = ce_scores.get(content, 0.0)
            mmr_score = mmr_scores.get(content, 0.0)
            combined_score = 0.5 * ce_score + 0.5 * mmr_score
            item = RerankedItem(
                content=content,
                score=candidate.get("score", 0.0),
                rerank_score=combined_score,
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                semantic_score=candidate.get("score", 0.0),
                method_used="combined",
            )
            combined.append(item)

        combined.sort(key=lambda x: x.rerank_score, reverse=True)
        for i, item in enumerate(combined[:top_k]):
            item.new_rank = i + 1
        return combined[:top_k]

    def _score_only_rerank(
        self, candidates: List[Dict[str, Any]], top_k: int
    ) -> List[RerankedItem]:
        items: List[RerankedItem] = []
        for i, candidate in enumerate(candidates):
            item = RerankedItem(
                content=candidate.get("content", ""),
                score=candidate.get("score", 0.0),
                rerank_score=candidate.get("score", 0.0),
                doc_id=candidate.get("doc_id", ""),
                chunk_id=candidate.get("chunk_id", ""),
                metadata=candidate.get("metadata", {}),
                original_rank=i + 1,
                method_used="score_only",
            )
            items.append(item)
        items.sort(key=lambda x: x.rerank_score, reverse=True)
        for i, item in enumerate(items[:top_k]):
            item.new_rank = i + 1
        return items[:top_k]

    def rerank_batch(
        self,
        query: str,
        batch_candidates: List[List[Dict[str, Any]]],
        top_k: int | None = None,
    ) -> List[RerankerResult]:
        return [
            self.rerank(query, candidates, top_k)
            for candidates in batch_candidates
        ]

    def compute_diversity(self, items: List[RerankedItem]) -> float:
        if len(items) <= 1:
            return 1.0
        total_pairs = 0
        total_similarity = 0.0
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                sim = self._similarity.shingled_jaccard(
                    items[i].content, items[j].content
                )
                total_similarity += sim
                total_pairs += 1
        if total_pairs == 0:
            return 1.0
        avg_similarity = total_similarity / total_pairs
        return 1.0 - avg_similarity
