"""
Document Retrieval for RAG Pipeline.

Provides semantic search, keyword search, hybrid retrieval, metadata filtering,
and reranking integration for retrieving relevant documents.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class RetrievalMode(Enum):
    """Document retrieval modes."""
    SEMANTIC = auto()
    KEYWORD = auto()
    HYBRID = auto()
    METADATA_ONLY = auto()


@dataclass
class RetrievalConfig:
    """Configuration for document retrieval."""
    mode: RetrievalMode = RetrievalMode.HYBRID
    top_k: int = 20
    final_k: int = 5
    similarity_threshold: float = 0.3
    semantic_weight: float = 0.7
    keyword_weight: float = 0.3
    use_reranking: bool = True
    rerank_top_k: int = 5
    enable_metadata_filter: bool = False
    dedup_results: bool = True
    score_threshold: float = 0.1


@dataclass
class SearchResult:
    """A single search result from retrieval."""
    content: str
    score: float
    doc_id: str = ""
    chunk_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    rank: int = 0
    retrieval_mode: str = ""
    semantic_score: float = 0.0
    keyword_score: float = 0.0
    combined_score: float = 0.0
    embedding: List[float] | None = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "score": self.score,
            "doc_id": self.doc_id,
            "chunk_id": self.chunk_id,
            "metadata": self.metadata,
            "rank": self.rank,
            "semantic_score": self.semantic_score,
            "keyword_score": self.keyword_score,
            "combined_score": self.combined_score,
        }


@dataclass
class RetrievalResult:
    """Aggregated result of a retrieval operation."""
    query: str
    results: List[SearchResult]
    total_candidates: int = 0
    retrieval_time_ms: float = 0.0
    mode_used: RetrievalMode = RetrievalMode.HYBRID
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.results)

    @property
    def top_score(self) -> float:
        return self.results[0].score if self.results else 0.0


class DocumentIndex:
    """In-memory document index for retrieval."""

    def __init__(self) -> None:
        self._documents: Dict[str, Dict[str, Any]] = {}
        self._chunks: List[Dict[str, Any]] = []
        self._embeddings: List[List[float]] = []
        self._id_map: Dict[int, str] = {}
        self._inverted_index: Dict[str, Set[int]] = defaultdict(set)
        self._doc_count = 0
        self._chunk_count = 0

    @property
    def size(self) -> int:
        return self._chunk_count

    @property
    def doc_count(self) -> int:
        return self._doc_count

    def add_document(
        self,
        doc_id: str,
        chunks: List[str],
        embeddings: List[List[float]] | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> int:
        self._documents[doc_id] = {
            "chunks": chunks,
            "metadata": metadata or {},
            "count": len(chunks),
        }
        start_idx = self._chunk_count
        for i, chunk in enumerate(chunks):
            idx = len(self._chunks)
            self._chunks.append({
                "content": chunk,
                "doc_id": doc_id,
                "chunk_index": i,
                "metadata": metadata or {},
            })
            if embeddings and i < len(embeddings):
                self._embeddings.append(embeddings[i])
            else:
                self._embeddings.append([])
            self._id_map[idx] = doc_id
            words = set(chunk.lower().split())
            for word in words:
                self._inverted_index[word].add(idx)
            self._chunk_count += 1
        self._doc_count += 1
        return start_idx

    def search_keyword(self, query: str, top_k: int = 20) -> List[Tuple[int, float]]:
        query_words = set(query.lower().split())
        scores: Dict[int, float] = defaultdict(float)
        for word in query_words:
            for idx in self._inverted_index.get(word, set()):
                scores[idx] += 1.0
        if not scores:
            return []
        for idx in scores:
            content = self._chunks[idx]["content"]
            word_count = len(content.split())
            scores[idx] /= max(1, math.log2(word_count + 1))
        sorted_results = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return sorted_results[:top_k]

    def get_chunk(self, idx: int) -> Dict[str, Any]:
        return self._chunks[idx]

    def get_embedding(self, idx: int) -> List[float]:
        if idx < len(self._embeddings):
            return self._embeddings[idx]
        return []

    def clear(self) -> None:
        self._documents.clear()
        self._chunks.clear()
        self._embeddings.clear()
        self._id_map.clear()
        self._inverted_index.clear()
        self._doc_count = 0
        self._chunk_count = 0


class KeywordRetriever:
    """Keyword-based document retrieval using TF-IDF-like scoring."""

    def __init__(self, index: DocumentIndex) -> None:
        self._index = index
        self._idf_cache: Dict[str, float] = {}

    def retrieve(self, query: str, top_k: int = 20) -> List[Tuple[int, float]]:
        return self._index.search_keyword(query, top_k)

    def compute_idf(self, term: str) -> float:
        if term in self._idf_cache:
            return self._idf_cache[term]
        doc_freq = len(self._index._inverted_index.get(term, set()))
        total_docs = self._index._chunk_count
        idf = math.log((total_docs + 1) / (doc_freq + 1)) + 1
        self._idf_cache[term] = idf
        return idf


class SemanticRetriever:
    """Semantic similarity-based document retrieval."""

    def __init__(self, index: DocumentIndex, embedder: Any = None) -> None:
        self._index = index
        self._embedder = embedder

    def retrieve(
        self, query_embedding: List[float], top_k: int = 20
    ) -> List[Tuple[int, float]]:
        if not query_embedding:
            return []
        scores: List[Tuple[int, float]] = []
        for idx in range(self._index.size):
            doc_emb = self._index.get_embedding(idx)
            if doc_emb and len(doc_emb) == len(query_embedding):
                sim = self._cosine_similarity(query_embedding, doc_emb)
                scores.append((idx, sim))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def _cosine_similarity(self, a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


class MetadataFilter:
    """Filters search results based on metadata criteria."""

    def __init__(self, filters: Dict[str, Any] | None = None) -> None:
        self._filters = filters or {}

    def apply(
        self, candidates: List[Tuple[int, float]], index: DocumentIndex
    ) -> List[Tuple[int, float]]:
        if not self._filters:
            return candidates
        filtered: List[Tuple[int, float]] = []
        for idx, score in candidates:
            chunk = index.get_chunk(idx)
            metadata = chunk.get("metadata", {})
            if self._matches(metadata):
                filtered.append((idx, score))
        return filtered

    def _matches(self, metadata: Dict[str, Any]) -> bool:
        for key, value in self._filters.items():
            meta_val = metadata.get(key)
            if meta_val is None:
                return False
            if isinstance(value, list):
                if meta_val not in value:
                    return False
            elif isinstance(value, dict):
                op = value.get("op", "eq")
                val = value.get("value")
                if op == "eq" and meta_val != val:
                    return False
                elif op == "ne" and meta_val == val:
                    return False
                elif op == "gt" and meta_val <= val:
                    return False
                elif op == "lt" and meta_val >= val:
                    return False
                elif op == "contains" and val not in str(meta_val):
                    return False
            else:
                if meta_val != value:
                    return False
        return True

    def update(self, filters: Dict[str, Any]) -> None:
        self._filters.update(filters)

    def clear(self) -> None:
        self._filters.clear()


class DocumentRetriever:
    """
    Multi-mode document retrieval engine.

    Supports semantic search, keyword search, hybrid retrieval with
    configurable weights, metadata filtering, and result deduplication.
    """

    def __init__(
        self,
        config: RetrievalConfig | None = None,
        index: DocumentIndex | None = None,
        embedder: Any = None,
    ) -> None:
        self._config = config or RetrievalConfig()
        self._index = index or DocumentIndex()
        self._embedder = embedder
        self._keyword_retriever = KeywordRetriever(self._index)
        self._semantic_retriever = SemanticRetriever(self._index, self._embedder)
        self._metadata_filter = MetadataFilter()
        self._retrieval_count = 0
        self._total_results = 0
        logger.info(
            "DocumentRetriever initialized: mode=%s, top_k=%d",
            self._config.mode.name,
            self._config.top_k,
        )

    @property
    def config(self) -> RetrievalConfig:
        return self._config

    @property
    def index(self) -> DocumentIndex:
        return self._index

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_retrievals": self._retrieval_count,
            "total_results": self._total_results,
            "index_size": self._index.size,
            "doc_count": self._index.doc_count,
        }

    def add_documents(
        self,
        documents: List[Dict[str, Any]],
    ) -> int:
        total_added = 0
        for doc in documents:
            doc_id = doc.get("doc_id", f"doc_{self._index.doc_count}")
            chunks = doc.get("chunks", [])
            embeddings = doc.get("embeddings", [])
            metadata = doc.get("metadata", {})
            if chunks:
                self._index.add_document(doc_id, chunks, embeddings, metadata)
                total_added += len(chunks)
        logger.info("Added %d documents (%d chunks)", len(documents), total_added)
        return total_added

    def add_document(
        self,
        doc_id: str,
        chunks: List[str],
        embeddings: List[List[float]] | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> int:
        return self._index.add_document(doc_id, chunks, embeddings, metadata)

    def retrieve(
        self,
        query: str,
        query_embedding: List[float] | None = None,
        metadata_filters: Dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> RetrievalResult:
        start = time.time()
        self._retrieval_count += 1
        k = top_k or self._config.top_k

        if metadata_filters:
            self._metadata_filter.update(metadata_filters)

        candidates: List[Tuple[int, float]] = []

        if self._config.mode in (RetrievalMode.SEMANTIC, RetrievalMode.HYBRID):
            if query_embedding:
                semantic_results = self._semantic_retriever.retrieve(query_embedding, k * 2)
                candidates.extend(semantic_results)
            elif self._embedder is not None:
                try:
                    emb_result = self._embedder.generate(query)
                    if hasattr(emb_result, "embeddings") and emb_result.embeddings:
                        embedding = emb_result.embeddings[0]
                        semantic_results = self._semantic_retriever.retrieve(embedding, k * 2)
                        candidates.extend(semantic_results)
                except Exception:
                    logger.debug("Embedding generation failed, falling back to keyword")

        if self._config.mode in (RetrievalMode.KEYWORD, RetrievalMode.HYBRID):
            keyword_results = self._keyword_retriever.retrieve(query, k * 2)
            if self._config.mode == RetrievalMode.HYBRID:
                kw_weight = self._config.keyword_weight
                sem_weight = self._config.semantic_weight
                candidates = self._merge_scores(
                    candidates, keyword_results, sem_weight, kw_weight
                )
            else:
                candidates.extend(keyword_results)

        if self._metadata_filter._filters:
            candidates = self._metadata_filter.apply(candidates, self._index)

        candidates.sort(key=lambda x: x[1], reverse=True)
        candidates = candidates[:k]

        results: List[SearchResult] = []
        seen_content: Set[str] = set()
        for rank, (idx, score) in enumerate(candidates):
            chunk = self._index.get_chunk(idx)
            content = chunk["content"]

            if self._config.dedup_results:
                content_hash = hash(content[:200])
                if content_hash in seen_content:
                    continue
                seen_content.add(content_hash)

            if score < self._config.score_threshold:
                continue

            result = SearchResult(
                content=content,
                score=score,
                doc_id=chunk.get("doc_id", ""),
                chunk_id=f"{chunk.get('doc_id', '')}_{chunk.get('chunk_index', 0)}",
                metadata=chunk.get("metadata", {}),
                rank=rank + 1,
                retrieval_mode=self._config.mode.name,
                combined_score=score,
            )
            results.append(result)

        elapsed = (time.time() - start) * 1000
        self._total_results += len(results)

        return RetrievalResult(
            query=query,
            results=results,
            total_candidates=len(candidates),
            retrieval_time_ms=elapsed,
            mode_used=self._config.mode,
        )

    def _merge_scores(
        self,
        semantic_results: List[Tuple[int, float]],
        keyword_results: List[Tuple[int, float]],
        sem_weight: float,
        kw_weight: float,
    ) -> List[Tuple[int, float]]:
        scores: Dict[int, float] = {}
        sem_map = {idx: score for idx, score in semantic_results}
        kw_map = {idx: score for idx, score in keyword_results}

        max_sem = max((s for _, s in semantic_results), default=1.0) or 1.0
        max_kw = max((s for _, s in keyword_results), default=1.0) or 1.0

        all_indices = set(sem_map.keys()) | set(kw_map.keys())
        for idx in all_indices:
            sem_norm = sem_map.get(idx, 0.0) / max_sem
            kw_norm = kw_map.get(idx, 0.0) / max_kw
            combined = sem_weight * sem_norm + kw_weight * kw_norm
            scores[idx] = combined

        return sorted(scores.items(), key=lambda x: x[1], reverse=True)

    def search_by_metadata(
        self, filters: Dict[str, Any], top_k: int = 20
    ) -> List[SearchResult]:
        self._metadata_filter.update(filters)
        all_indices = list(range(self._index.size))
        filtered = self._metadata_filter.apply(
            [(idx, 1.0) for idx in all_indices], self._index
        )
        filtered.sort(key=lambda x: x[1], reverse=True)
        results: List[SearchResult] = []
        for rank, (idx, score) in enumerate(filtered[:top_k]):
            chunk = self._index.get_chunk(idx)
            results.append(SearchResult(
                content=chunk["content"],
                score=score,
                doc_id=chunk.get("doc_id", ""),
                metadata=chunk.get("metadata", {}),
                rank=rank + 1,
            ))
        return results

    def get_document(self, doc_id: str) -> List[str]:
        doc = self._index._documents.get(doc_id)
        return doc["chunks"] if doc else []

    def delete_document(self, doc_id: str) -> bool:
        if doc_id in self._index._documents:
            del self._index._documents[doc_id]
            self._index._chunks = [
                c for c in self._index._chunks if c.get("doc_id") != doc_id
            ]
            self._index._chunk_count = len(self._index._chunks)
            self._index._doc_count = len(self._index._documents)
            return True
        return False

    def clear(self) -> None:
        self._index.clear()
        self._retrieval_count = 0
        self._total_results = 0
