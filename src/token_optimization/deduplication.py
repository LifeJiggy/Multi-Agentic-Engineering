"""Response deduplication for the Multi-Agent Engineering System.

Provides semantic near-duplicate detection, hash-based exact dedup,
response clustering, and cache integration for token savings.
"""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class DedupMethod(Enum):
    """Deduplication methods available."""

    EXACT_HASH = "exact_hash"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


@dataclass
class DedupEntry:
    """A stored response entry in the dedup index."""

    response_id: str
    text: str
    text_hash: str
    embedding: List[float]
    token_count: int
    model: str
    created_at: float = field(default_factory=time.monotonic)
    access_count: int = 0
    last_accessed: float = field(default_factory=time.monotonic)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def age_seconds(self) -> float:
        return time.monotonic() - self.created_at

    def touch(self) -> None:
        self.last_accessed = time.monotonic()
        self.access_count += 1


@dataclass
class DedupResult:
    """Result of a deduplication check."""

    is_duplicate: bool
    method: DedupMethod
    similarity_score: float
    original_id: Optional[str] = None
    original_text: Optional[str] = None
    tokens_saved: int = 0
    cost_saved_usd: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DedupCluster:
    """A cluster of similar responses."""

    cluster_id: str
    response_ids: List[str]
    representative_text: str
    representative_id: str
    avg_similarity: float
    size: int
    total_tokens_saved: int = 0


@dataclass
class DedupStats:
    """Aggregate deduplication statistics."""

    total_checks: int = 0
    exact_hits: int = 0
    semantic_hits: int = 0
    total_duplicates: int = 0
    total_unique: int = 0
    total_tokens_saved: int = 0
    total_cost_saved_usd: float = 0.0
    avg_similarity_score: float = 0.0
    index_size: int = 0
    avg_cluster_size: float = 0.0
    largest_cluster: int = 0

    @property
    def duplicate_rate(self) -> float:
        total = self.total_duplicates + self.total_unique
        return self.total_duplicates / total if total > 0 else 0.0

    @property
    def hit_rate(self) -> float:
        return self.total_duplicates / self.total_checks if self.total_checks > 0 else 0.0


class SemanticDedup:
    """Semantic near-duplicate detection with hash-based exact matching.

    Uses character n-gram Jaccard similarity for semantic comparison
    and SHA-256 hashing for exact matching. For production use with
    high accuracy requirements, replace _compute_embedding() with a
    real embedding model (e.g., sentence-transformers).

    Thread-safe: all operations are protected by a reentrant lock.
    """

    def __init__(
        self,
        similarity_threshold: float = 0.85,
        max_responses: int = 10000,
        hash_algorithm: str = "sha256",
        token_cost_per_1k: float = 0.006,
        ngram_size: int = 3,
        enable_clustering: bool = True,
    ) -> None:
        self._similarity_threshold = similarity_threshold
        self._max_responses = max_responses
        self._hash_algorithm = hash_algorithm
        self._token_cost_per_1k = token_cost_per_1k
        self._ngram_size = ngram_size
        self._enable_clustering = enable_clustering

        self._lock = threading.RLock()
        self._entries: Dict[str, DedupEntry] = {}
        self._hash_index: Dict[str, str] = {}
        self._ngram_index: Dict[str, Set[str]] = {}
        self._clusters: Dict[str, DedupCluster] = {}
        self._response_to_cluster: Dict[str, str] = {}

        self._stats = DedupStats()
        self._check_history: deque[DedupResult] = deque(maxlen=5000)
        self._id_counter: int = 0

        logger.info(
            "SemanticDedup initialized (threshold=%.2f, max=%d, ngram=%d)",
            self._similarity_threshold,
            self._max_responses,
            self._ngram_size,
        )

    # ---- Core API ----

    def is_duplicate(
        self,
        text: str,
        threshold: Optional[float] = None,
        token_count: int = 0,
        model: str = "",
    ) -> DedupResult:
        """Check if *text* is a duplicate of any stored response.

        Returns a DedupResult with similarity score and the original
        response if a match is found.
        """
        threshold = threshold if threshold is not None else self._similarity_threshold
        text_hash = self._hash_text(text)
        text_embedding = self._compute_embedding(text)

        with self._lock:
            self._stats.total_checks += 1

            # 1. Exact hash match (fast path)
            if text_hash in self._hash_index:
                original_id = self._hash_index[text_hash]
                entry = self._entries.get(original_id)
                if entry is not None:
                    entry.touch()
                    result = DedupResult(
                        is_duplicate=True,
                        method=DedupMethod.EXACT_HASH,
                        similarity_score=1.0,
                        original_id=original_id,
                        original_text=entry.text,
                        tokens_saved=token_count if token_count > 0 else entry.token_count,
                        cost_saved_usd=self._estimate_cost(token_count or entry.token_count),
                        metadata={"hash_match": True},
                    )
                    self._stats.exact_hits += 1
                    self._stats.total_duplicates += 1
                    self._stats.total_tokens_saved += result.tokens_saved
                    self._stats.total_cost_saved_usd += result.cost_saved_usd
                    self._check_history.append(result)
                    logger.debug(
                        "Exact dedup hit: id=%s tokens_saved=%d",
                        original_id,
                        result.tokens_saved,
                    )
                    return result

            # 2. Semantic similarity check (n-gram index lookup)
            candidates = self._find_candidates(text_embedding)
            best_entry: Optional[DedupEntry] = None
            best_score = 0.0

            for candidate_id in candidates:
                entry = self._entries.get(candidate_id)
                if entry is None:
                    continue
                score = self._similarity(text_embedding, entry.embedding)
                if score > best_score:
                    best_score = score
                    best_entry = entry

            if best_entry is not None and best_score >= threshold:
                best_entry.touch()
                tokens_saved = token_count if token_count > 0 else best_entry.token_count
                result = DedupResult(
                    is_duplicate=True,
                    method=DedupMethod.SEMANTIC,
                    similarity_score=best_score,
                    original_id=best_entry.response_id,
                    original_text=best_entry.text,
                    tokens_saved=tokens_saved,
                    cost_saved_usd=self._estimate_cost(tokens_saved),
                    metadata={"semantic_match": True, "score": best_score},
                )
                self._stats.semantic_hits += 1
                self._stats.total_duplicates += 1
                self._stats.total_tokens_saved += tokens_saved
                self._stats.total_cost_saved_usd += result.cost_saved_usd
                self._check_history.append(result)
                logger.debug(
                    "Semantic dedup hit: id=%s score=%.3f tokens_saved=%d",
                    best_entry.response_id,
                    best_score,
                    tokens_saved,
                )
                return result

            # 3. No match - record as unique
            self._stats.total_unique += 1
            result = DedupResult(
                is_duplicate=False,
                method=DedupMethod.SEMANTIC,
                similarity_score=best_score if best_entry else 0.0,
                metadata={"candidates_checked": len(candidates)},
            )
            self._check_history.append(result)
            return result

    def add_response(
        self,
        text: str,
        response_id: Optional[str] = None,
        token_count: int = 0,
        model: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DedupEntry:
        """Add a response to the dedup index.

        Returns the created DedupEntry.
        """
        with self._lock:
            if response_id is None:
                self._id_counter += 1
                response_id = f"resp_{self._id_counter}_{int(time.time())}"

            text_hash = self._hash_text(text)
            embedding = self._compute_embedding(text)

            entry = DedupEntry(
                response_id=response_id,
                text=text,
                text_hash=text_hash,
                embedding=embedding,
                token_count=token_count,
                model=model,
                metadata=metadata or {},
            )

            self._entries[response_id] = entry
            self._hash_index[text_hash] = response_id

            # Update n-gram index
            for ng in self._compute_ngrams(text):
                self._ngram_index.setdefault(ng, set()).add(response_id)

            # Update clustering
            if self._enable_clustering:
                self._update_clusters(entry)

            self._evict_if_needed()
            logger.debug(
                "Added response: id=%s tokens=%d model=%s",
                response_id,
                token_count,
                model,
            )
            return entry

    def find_similar(
        self,
        text: str,
        limit: int = 10,
        threshold: Optional[float] = None,
    ) -> List[Tuple[str, float]]:
        """Find responses similar to *text*.

        Returns list of (response_id, similarity_score) tuples,
        sorted by similarity descending.
        """
        threshold = threshold if threshold is not None else self._similarity_threshold
        embedding = self._compute_embedding(text)

        with self._lock:
            candidates = self._find_candidates(embedding)
            scored: List[Tuple[str, float]] = []

            for candidate_id in candidates:
                entry = self._entries.get(candidate_id)
                if entry is None:
                    continue
                score = self._similarity(embedding, entry.embedding)
                if score >= threshold:
                    scored.append((candidate_id, score))

            scored.sort(key=lambda x: x[1], reverse=True)
            return scored[:limit]

    def cluster_responses(
        self,
        texts: List[str],
        threshold: Optional[float] = None,
    ) -> List[DedupCluster]:
        """Cluster a batch of texts by similarity.

        Returns dedup clusters with representative texts.
        """
        threshold = threshold if threshold is not None else self._similarity_threshold
        embeddings = [self._compute_embedding(t) for t in texts]
        n = len(texts)

        # Build similarity matrix
        assigned: Dict[int, int] = {}
        clusters: Dict[int, List[int]] = {}
        cluster_counter = 0

        for i in range(n):
            if i in assigned:
                continue
            cluster_id = cluster_counter
            cluster_counter += 1
            clusters[cluster_id] = [i]
            assigned[i] = cluster_id

            for j in range(i + 1, n):
                if j in assigned:
                    continue
                score = self._similarity(embeddings[i], embeddings[j])
                if score >= threshold:
                    clusters[cluster_id].append(j)
                    assigned[j] = cluster_id

        result_clusters: List[DedupCluster] = []
        for cid, members in clusters.items():
            representative_idx = members[0]
            rep_text = texts[representative_idx]
            rep_id = f"cluster_{cid}_rep"

            avg_sim = 0.0
            if len(members) > 1:
                sims = []
                for mi in range(len(members)):
                    for mj in range(mi + 1, len(members)):
                        sims.append(self._similarity(embeddings[members[mi]], embeddings[members[mj]]))
                avg_sim = sum(sims) / len(sims) if sims else 1.0

            total_tokens_saved = sum(
                max(0, len(texts[m].split()) - len(rep_text.split())) for m in members[1:]
            )

            result_clusters.append(
                DedupCluster(
                    cluster_id=f"cluster_{cid}",
                    response_ids=[f"resp_{m}" for m in members],
                    representative_text=rep_text,
                    representative_id=rep_id,
                    avg_similarity=avg_sim,
                    size=len(members),
                    total_tokens_saved=total_tokens_saved,
                )
            )

        return result_clusters

    def remove_response(self, response_id: str) -> bool:
        """Remove a response from the dedup index."""
        with self._lock:
            entry = self._entries.pop(response_id, None)
            if entry is None:
                return False

            self._hash_index.pop(entry.text_hash, None)
            for ng in self._compute_ngrams(entry.text):
                bucket = self._ngram_index.get(ng)
                if bucket:
                    bucket.discard(response_id)
                    if not bucket:
                        del self._ngram_index[ng]

            cluster_id = self._response_to_cluster.pop(response_id, None)
            if cluster_id and cluster_id in self._clusters:
                cluster = self._clusters[cluster_id]
                cluster.response_ids = [
                    rid for rid in cluster.response_ids if rid != response_id
                ]
                if not cluster.response_ids:
                    del self._clusters[cluster_id]

            logger.debug("Removed response: id=%s", response_id)
            return True

    def clear(self) -> int:
        """Clear the entire dedup index. Returns number of entries removed."""
        with self._lock:
            count = len(self._entries)
            self._entries.clear()
            self._hash_index.clear()
            self._ngram_index.clear()
            self._clusters.clear()
            self._response_to_cluster.clear()
            self._stats = DedupStats()
            return count

    # ---- Stats ----

    def get_stats(self) -> DedupStats:
        """Return aggregate deduplication statistics."""
        with self._lock:
            stats = DedupStats(
                total_checks=self._stats.total_checks,
                exact_hits=self._stats.exact_hits,
                semantic_hits=self._stats.semantic_hits,
                total_duplicates=self._stats.total_duplicates,
                total_unique=self._stats.total_unique,
                total_tokens_saved=self._stats.total_tokens_saved,
                total_cost_saved_usd=self._stats.total_cost_saved_usd,
                index_size=len(self._entries),
            )
            total = stats.total_duplicates + stats.total_unique
            if total > 0:
                avg_sim_sum = sum(
                    r.similarity_score
                    for r in self._check_history
                    if r.is_duplicate
                )
                dup_count = sum(1 for r in self._check_history if r.is_duplicate)
                stats.avg_similarity_score = avg_sim_sum / dup_count if dup_count > 0 else 0.0

            if self._clusters:
                sizes = [c.size for c in self._clusters.values()]
                stats.avg_cluster_size = sum(sizes) / len(sizes)
                stats.largest_cluster = max(sizes)

            return stats

    def get_check_history(
        self,
        limit: int = 100,
        duplicates_only: bool = False,
    ) -> List[DedupResult]:
        """Return recent dedup check results."""
        with self._lock:
            results: List[DedupResult] = []
            for r in reversed(self._check_history):
                if duplicates_only and not r.is_duplicate:
                    continue
                results.append(r)
                if len(results) >= limit:
                    break
            return results

    def export_index(self) -> Dict[str, Any]:
        """Export the dedup index for persistence."""
        with self._lock:
            return {
                "entries": {
                    rid: {
                        "text": e.text,
                        "text_hash": e.text_hash,
                        "token_count": e.token_count,
                        "model": e.model,
                        "access_count": e.access_count,
                        "metadata": e.metadata,
                    }
                    for rid, e in self._entries.items()
                },
                "stats": {
                    "total_checks": self._stats.total_checks,
                    "total_duplicates": self._stats.total_duplicates,
                    "total_tokens_saved": self._stats.total_tokens_saved,
                },
                "id_counter": self._id_counter,
            }

    def import_index(self, data: Dict[str, Any]) -> int:
        """Import a previously exported dedup index. Returns entries imported."""
        entries_data = data.get("entries", {})
        count = 0
        for rid, edata in entries_data.items():
            text = edata.get("text", "")
            if not text:
                continue
            self.add_response(
                text=text,
                response_id=rid,
                token_count=edata.get("token_count", 0),
                model=edata.get("model", ""),
                metadata=edata.get("metadata", {}),
            )
            count += 1
        self._id_counter = max(self._id_counter, data.get("id_counter", 0))
        logger.info("Imported %d dedup entries", count)
        return count

    # ---- Internal helpers ----

    def _hash_text(self, text: str) -> str:
        """Compute hash for exact matching."""
        normalized = text.strip().lower()
        if self._hash_algorithm == "sha256":
            return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        return hashlib.md5(normalized.encode("utf-8")).hexdigest()

    def _compute_embedding(self, text: str) -> List[float]:
        """Compute a simple embedding for semantic comparison.

        Uses character n-gram frequency vector. For production,
        replace with a real embedding model.
        """
        ngrams = self._compute_ngrams(text)
        if not ngrams:
            return []

        # Create frequency vector from sorted n-grams
        sorted_ngrams = sorted(ngrams)
        vocab_size = 1000  # Fixed vocab size for consistency
        embedding: List[float] = [0.0] * vocab_size

        for ng in sorted_ngrams:
            idx = hash(ng) % vocab_size
            embedding[idx] += 1.0

        # Normalize
        norm = math.sqrt(sum(x * x for x in embedding))
        if norm > 0:
            embedding = [x / norm for x in embedding]

        return embedding

    def _compute_ngrams(self, text: str) -> Set[str]:
        """Compute character n-grams for a text."""
        if not text:
            return set()
        text_lower = text.lower()
        ngrams: Set[str] = set()
        for i in range(max(0, len(text_lower) - self._ngram_size + 1)):
            ngrams.add(text_lower[i : i + self._ngram_size])
        return ngrams

    def _find_candidates(self, embedding: List[float]) -> Set[str]:
        """Find candidate responses using n-gram index."""
        candidates: Set[str] = set()
        # Use embedding to find approximate matches via n-gram overlap
        non_zero_indices = [i for i, v in enumerate(embedding) if v > 0]
        for idx in non_zero_indices[:20]:  # Limit to top features
            ng_key = f"feat_{idx}"
            candidates.update(self._ngram_index.get(ng_key, set()))
        return candidates

    def _similarity(self, a: List[float], b: List[float]) -> float:
        """Compute cosine similarity between two embeddings."""
        if not a or not b:
            return 0.0
        min_len = min(len(a), len(b))
        dot = sum(a[i] * b[i] for i in range(min_len))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _estimate_cost(self, token_count: int) -> float:
        """Estimate cost savings in USD."""
        return (token_count / 1000.0) * self._token_cost_per_1k

    def _update_clusters(self, entry: DedupEntry) -> None:
        """Update clusters with a new entry."""
        best_cluster: Optional[str] = None
        best_score = 0.0

        for cid, cluster in self._clusters.items():
            rep_entry = self._entries.get(cluster.representative_id)
            if rep_entry is None:
                continue
            score = self._similarity(entry.embedding, rep_entry.embedding)
            if score > best_score and score >= self._similarity_threshold:
                best_score = score
                best_cluster = cid

        if best_cluster is not None:
            cluster = self._clusters[best_cluster]
            cluster.response_ids.append(entry.response_id)
            cluster.size = len(cluster.response_ids)
            self._response_to_cluster[entry.response_id] = best_cluster
        else:
            cid = f"cluster_{len(self._clusters)}"
            self._clusters[cid] = DedupCluster(
                cluster_id=cid,
                response_ids=[entry.response_id],
                representative_text=entry.text,
                representative_id=entry.response_id,
                avg_similarity=1.0,
                size=1,
            )
            self._response_to_cluster[entry.response_id] = cid

    def _evict_if_needed(self) -> None:
        """Evict oldest entries if index exceeds max size."""
        while len(self._entries) > self._max_responses:
            oldest_id = min(
                self._entries.keys(),
                key=lambda k: self._entries[k].created_at,
            )
            self.remove_response(oldest_id)


def create_dedup(
    threshold: float = 0.85,
    max_responses: int = 10000,
    token_cost_per_1k: float = 0.006,
) -> SemanticDedup:
    """Factory for creating a configured SemanticDedup instance."""
    return SemanticDedup(
        similarity_threshold=threshold,
        max_responses=max_responses,
        token_cost_per_1k=token_cost_per_1k,
    )
