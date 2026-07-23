"""
Knowledge indexing subsystem.

Provides multiple index structures for efficient knowledge retrieval:
full-text inverted index, semantic embedding index, category/tag index,
and source-based index. Supports incremental updates and full rebuilds.
"""

from __future__ import annotations

import collections
import hashlib
import logging
import math
import re
import time
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    TypeVar,
    Union,
)

from .base import (
    EdgeType,
    GraphNode,
    InMemoryKnowledgeStore,
    KnowledgeItem,
    KnowledgeMetadata,
    KnowledgeStatus,
    KnowledgeType,
    BaseKnowledgeStore,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Tokenizer / Text Processing
# ---------------------------------------------------------------------------

# Common English stop words
STOP_WORDS: FrozenSet[str] = frozenset({
    "a", "an", "the", "and", "or", "but", "is", "are", "was", "were",
    "be", "been", "being", "have", "has", "had", "do", "does", "did",
    "will", "would", "could", "should", "may", "might", "shall", "can",
    "to", "of", "in", "for", "on", "with", "at", "by", "from", "as",
    "into", "through", "during", "before", "after", "above", "below",
    "between", "out", "off", "over", "under", "again", "further", "then",
    "once", "here", "there", "when", "where", "why", "how", "all", "both",
    "each", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "s", "t",
    "just", "don", "now",
})


def tokenize(text: str) -> List[str]:
    """
    Tokenize text into lowercase word tokens.

    Strips punctuation, splits on whitespace, and filters stop words.
    """
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", text)
    return [t for t in tokens if t not in STOP_WORDS and len(t) > 1]


def compute_tf(tokens: List[str]) -> Dict[str, float]:
    """Compute term frequency for a list of tokens."""
    counts: Dict[str, int] = collections.Counter(tokens)
    total = len(tokens) if tokens else 1
    return {term: count / total for term, count in counts.items()}


# ---------------------------------------------------------------------------
# Index Entry
# ---------------------------------------------------------------------------

@dataclass
class IndexEntry:
    """A single entry in an index, linking to a knowledge item."""

    item_id: str
    score: float = 1.0
    field: str = "content"  # Which field this index entry is from
    position: int = 0       # Token position in the field
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class IndexStats:
    """Statistics for an index."""

    total_items: int = 0
    total_terms: int = 0
    total_entries: int = 0
    last_rebuild: Optional[datetime] = None
    last_update: Optional[datetime] = None
    build_time_seconds: float = 0.0
    avg_terms_per_item: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_items": self.total_items,
            "total_terms": self.total_terms,
            "total_entries": self.total_entries,
            "last_rebuild": self.last_rebuild.isoformat() if self.last_rebuild else None,
            "last_update": self.last_update.isoformat() if self.last_update else None,
            "build_time_seconds": round(self.build_time_seconds, 3),
            "avg_terms_per_item": round(self.avg_terms_per_item, 2),
        }


# ---------------------------------------------------------------------------
# Full-Text Inverted Index
# ---------------------------------------------------------------------------

class FullTextIndex:
    """
    Inverted index for full-text search over knowledge items.

    Maps each unique token to a list of (item_id, score) pairs. Supports
    incremental updates, configurable tokenization, and relevance scoring.
    """

    def __init__(self, *, use_stemming: bool = False) -> None:
        self._index: Dict[str, List[IndexEntry]] = defaultdict(list)
        self._item_terms: Dict[str, List[str]] = {}
        self._doc_count: int = 0
        self._stats = IndexStats()
        self._lock = threading.Lock()
        logger.info("FullTextIndex initialized")

    @property
    def stats(self) -> IndexStats:
        return self._stats

    def index_item(self, item: KnowledgeItem) -> int:
        """
        Index a single knowledge item. Returns the number of terms added.

        If the item already exists, it is re-indexed (old entries removed first).
        """
        with self._lock:
            return self._index_item_internal(item)

    def _index_item_internal(self, item: KnowledgeItem) -> int:
        """Internal indexing without lock (caller must hold lock)."""
        # Remove old entries if re-indexing
        if item.id in self._item_terms:
            old_terms = self._item_terms[item.id]
            for term in old_terms:
                self._index[term] = [
                    e for e in self._index[term] if e.item_id != item.id
                ]
                if not self._index[term]:
                    del self._index[term]
        else:
            self._doc_count += 1

        # Tokenize and compute TF
        combined_text = f"{item.title} {item.content}"
        tokens = tokenize(combined_text)
        tf_scores = compute_tf(tokens)

        entries_added = 0
        for i, token in enumerate(tokens):
            if token not in tf_scores:
                continue
            entry = IndexEntry(
                item_id=item.id,
                score=tf_scores[token],
                field="title" if i < len(tokenize(item.title)) else "content",
                position=i,
            )
            self._index[token].append(entry)
            entries_added += 1

        self._item_terms[item.id] = tokens
        self._update_stats()
        return entries_added

    def remove_item(self, item_id: str) -> bool:
        """Remove an item from the index. Returns True if it was indexed."""
        with self._lock:
            if item_id not in self._item_terms:
                return False

            terms = self._item_terms.pop(item_id)
            for term in terms:
                self._index[term] = [
                    e for e in self._index[term] if e.item_id != item_id
                ]
                if not self._index[term]:
                    del self._index[term]

            self._doc_count -= 1
            self._update_stats()
            return True

    def search(
        self,
        query: str,
        *,
        max_results: int = 20,
        min_score: float = 0.0,
    ) -> List[Tuple[str, float]]:
        """
        Search the index for items matching the query.

        Returns list of (item_id, relevance_score) sorted by score descending.
        Uses TF-IDF scoring.
        """
        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        scores: Dict[str, float] = defaultdict(float)

        for token in query_tokens:
            if token not in self._index:
                continue

            # IDF: log(N / df) where N = total docs, df = docs containing term
            df = len(self._index[token])
            idf = math.log((self._doc_count + 1) / (df + 1)) + 1

            for entry in self._index[token]:
                scores[entry.item_id] += entry.score * idf

        # Normalize scores
        if scores:
            max_score = max(scores.values())
            if max_score > 0:
                scores = {k: v / max_score for k, v in scores.items()}

        # Sort and filter
        results = [
            (item_id, score)
            for item_id, score in scores.items()
            if score >= min_score
        ]
        results.sort(key=lambda x: x[1], reverse=True)
        return results[:max_results]

    def get_indexed_item_ids(self) -> Set[str]:
        """Return set of all indexed item IDs."""
        return set(self._item_terms.keys())

    def build_from_store(self, store: BaseKnowledgeStore) -> int:
        """Rebuild the entire index from a knowledge store."""
        start_time = time.monotonic()
        with self._lock:
            self.clear()
            items = store.list_all(limit=100_000)
            for item in items:
                self._index_item_internal(item)
            elapsed = time.monotonic() - start_time
            self._stats.last_rebuild = datetime.now(timezone.utc)
            self._stats.build_time_seconds = elapsed
            logger.info(
                "FullTextIndex rebuilt: %d items, %.3fs", len(items), elapsed
            )
            return len(items)

    def clear(self) -> None:
        """Clear all index entries."""
        self._index.clear()
        self._item_terms.clear()
        self._doc_count = 0
        self._stats = IndexStats()

    def _update_stats(self) -> None:
        """Recalculate index statistics."""
        self._stats.total_items = self._doc_count
        self._stats.total_terms = len(self._index)
        self._stats.total_entries = sum(
            len(entries) for entries in self._index.values()
        )
        self._stats.last_update = datetime.now(timezone.utc)
        if self._doc_count > 0:
            self._stats.avg_terms_per_item = (
                sum(len(t) for t in self._item_terms.values()) / self._doc_count
            )

    def suggest(self, prefix: str, limit: int = 10) -> List[str]:
        """Auto-suggest terms that start with the given prefix."""
        prefix_lower = prefix.lower()
        suggestions = [
            term for term in self._index
            if term.startswith(prefix_lower)
        ]
        suggestions.sort(key=lambda t: len(self._index[t]), reverse=True)
        return suggestions[:limit]


# ---------------------------------------------------------------------------
# Semantic Index with Embeddings
# ---------------------------------------------------------------------------

@dataclass
class EmbeddingEntry:
    """An entry in the semantic index."""

    item_id: str
    embedding: List[float]
    norm: float = 0.0

    def __post_init__(self) -> None:
        if self.norm == 0.0 and self.embedding:
            self.norm = math.sqrt(sum(x * x for x in self.embedding))


class SemanticIndex:
    """
    Approximate nearest-neighbor index using cosine similarity.

    Stores embeddings as dense float vectors. For production use,
    integrate with a vector database (Pinecone, Weaviate, Qdrant).
    This implementation provides an in-memory fallback.
    """

    def __init__(self, dimensions: int = 384) -> None:
        self._dimensions = dimensions
        self._entries: Dict[str, EmbeddingEntry] = {}
        self._stats = IndexStats()
        logger.info("SemanticIndex initialized (dims=%d)", dimensions)

    @property
    def stats(self) -> IndexStats:
        return self._stats

    def add_item(
        self, item_id: str, embedding: List[float], *, replace: bool = True
    ) -> None:
        """Add or update an item's embedding."""
        if len(embedding) != self._dimensions:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self._dimensions}, "
                f"got {len(embedding)}"
            )

        entry = EmbeddingEntry(item_id=item_id, embedding=embedding)
        self._entries[item_id] = entry
        self._stats.total_items = len(self._entries)
        self._stats.last_update = datetime.now(timezone.utc)

    def remove_item(self, item_id: str) -> bool:
        """Remove an item from the index."""
        removed = self._entries.pop(item_id, None)
        if removed:
            self._stats.total_items = len(self._entries)
        return removed is not None

    def search(
        self,
        query_embedding: List[float],
        *,
        max_results: int = 20,
        min_similarity: float = 0.0,
    ) -> List[Tuple[str, float]]:
        """
        Find items most similar to the query embedding.

        Returns list of (item_id, cosine_similarity) sorted by similarity.
        """
        if len(query_embedding) != self._dimensions:
            raise ValueError(
                f"Query embedding dimension mismatch: expected {self._dimensions}, "
                f"got {len(query_embedding)}"
            )

        query_norm = math.sqrt(sum(x * x for x in query_embedding))
        if query_norm == 0:
            return []

        results: List[Tuple[str, float]] = []
        for item_id, entry in self._entries.items():
            similarity = self._cosine_similarity(
                query_embedding, query_norm, entry.embedding, entry.norm
            )
            if similarity >= min_similarity:
                results.append((item_id, similarity))

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:max_results]

    @staticmethod
    def _cosine_similarity(
        a: List[float], a_norm: float, b: List[float], b_norm: float
    ) -> float:
        """Compute cosine similarity between two vectors."""
        if a_norm == 0 or b_norm == 0:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        return dot / (a_norm * b_norm)

    def build_from_items(
        self,
        items: List[KnowledgeItem],
        embed_fn: Callable[[str], List[float]],
    ) -> int:
        """Build index by computing embeddings for all items."""
        start = time.monotonic()
        count = 0
        for item in items:
            try:
                text = f"{item.title} {item.content}"
                embedding = embed_fn(text)
                self.add_item(item.id, embedding)
                count += 1
            except Exception as exc:
                logger.warning("Failed to embed item %s: %s", item.id, exc)

        self._stats.last_rebuild = datetime.now(timezone.utc)
        self._stats.build_time_seconds = time.monotonic() - start
        logger.info("SemanticIndex built: %d items in %.3fs", count, self._stats.build_time_seconds)
        return count

    def clear(self) -> None:
        """Remove all entries."""
        self._entries.clear()
        self._stats = IndexStats()

    def compute_embedding(self, text: str) -> List[float]:
        """
        Default embedding using character-level hashing.

        For production, replace with a proper embedding model
        (sentence-transformers, OpenAI embeddings, etc.).
        """
        import hashlib
        result = [0.0] * self._dimensions
        words = tokenize(text)
        for word in words:
            h = hashlib.sha256(word.encode()).digest()
            for i in range(self._dimensions):
                result[i] += (h[i % len(h)] / 255.0) * 2 - 1

        norm = math.sqrt(sum(x * x for x in result))
        if norm > 0:
            result = [x / norm for x in result]
        return result


# ---------------------------------------------------------------------------
# Category / Tag Index
# ---------------------------------------------------------------------------

class CategoryIndex:
    """
    Index for fast lookup by knowledge type, tags, and custom categories.

    Maintains forward and reverse mappings for bidirectional lookup.
    """

    def __init__(self) -> None:
        self._by_type: Dict[KnowledgeType, Set[str]] = defaultdict(set)
        self._by_tag: Dict[str, Set[str]] = defaultdict(set)
        self._by_status: Dict[KnowledgeStatus, Set[str]] = defaultdict(set)
        self._item_tags: Dict[str, Set[str]] = {}
        self._item_type: Dict[str, KnowledgeType] = {}
        self._item_status: Dict[str, KnowledgeStatus] = {}
        self._stats = IndexStats()
        logger.info("CategoryIndex initialized")

    @property
    def stats(self) -> IndexStats:
        return self._stats

    def index_item(self, item: KnowledgeItem) -> None:
        """Add or update an item in the category index."""
        # Remove old mappings
        self._remove_item_mappings(item.id)

        # Type mapping
        self._by_type[item.knowledge_type].add(item.id)
        self._item_type[item.id] = item.knowledge_type

        # Status mapping
        self._by_status[item.status].add(item.id)
        self._item_status[item.id] = item.status

        # Tag mappings
        item_tags: Set[str] = set()
        for tag in item.metadata.tags:
            tag_lower = tag.lower()
            self._by_tag[tag_lower].add(item.id)
            item_tags.add(tag_lower)
        self._item_tags[item.id] = item_tags

        self._stats.total_items = len(self._item_type)
        self._stats.last_update = datetime.now(timezone.utc)

    def remove_item(self, item_id: str) -> bool:
        """Remove an item from all category indices."""
        return self._remove_item_mappings(item_id)

    def _remove_item_mappings(self, item_id: str) -> bool:
        """Remove all mappings for an item."""
        found = False

        # Remove from type index
        old_type = self._item_type.pop(item_id, None)
        if old_type and item_id in self._by_type.get(old_type, set()):
            self._by_type[old_type].discard(item_id)
            found = True

        # Remove from status index
        old_status = self._item_status.pop(item_id, None)
        if old_status and item_id in self._by_status.get(old_status, set()):
            self._by_status[old_status].discard(item_id)
            found = True

        # Remove from tag indices
        old_tags = self._item_tags.pop(item_id, set())
        for tag in old_tags:
            self._by_tag[tag].discard(item_id)
        if old_tags:
            found = True

        return found

    def get_by_type(self, ktype: KnowledgeType) -> Set[str]:
        """Get all item IDs of a given knowledge type."""
        return set(self._by_type.get(ktype, set()))

    def get_by_tag(self, tag: str) -> Set[str]:
        """Get all item IDs with a specific tag."""
        return set(self._by_tag.get(tag.lower(), set()))

    def get_by_status(self, status: KnowledgeStatus) -> Set[str]:
        """Get all item IDs with a specific status."""
        return set(self._by_status.get(status, set()))

    def get_item_tags(self, item_id: str) -> Set[str]:
        """Get all tags for a specific item."""
        return set(self._item_tags.get(item_id, set()))

    def search_by_tags(
        self,
        tags: List[str],
        *,
        match_all: bool = False,
    ) -> Set[str]:
        """
        Find items matching tags.

        match_all=True: intersection (all tags required)
        match_all=False: union (any tag matches)
        """
        tag_sets = [self.get_by_tag(t) for t in tags]
        if not tag_sets:
            return set()

        if match_all:
            return tag_sets[0].intersection(*tag_sets[1:])
        else:
            return tag_sets[0].union(*tag_sets[1:])

    def get_tag_counts(self) -> Dict[str, int]:
        """Return a mapping of tag to number of items using it."""
        return {
            tag: len(item_ids)
            for tag, item_ids in self._by_tag.items()
            if item_ids
        }

    def get_type_counts(self) -> Dict[str, int]:
        """Return a mapping of type name to count."""
        return {
            str(ktype): len(ids)
            for ktype, ids in self._by_type.items()
            if ids
        }

    def build_from_store(self, store: BaseKnowledgeStore) -> int:
        """Rebuild the entire category index from a store."""
        items = store.list_all(limit=100_000)
        for item in items:
            self.index_item(item)
        self._stats.last_rebuild = datetime.now(timezone.utc)
        logger.info("CategoryIndex built: %d items", len(items))
        return len(items)

    def clear(self) -> None:
        """Clear all index data."""
        self._by_type.clear()
        self._by_tag.clear()
        self._by_status.clear()
        self._item_tags.clear()
        self._item_type.clear()
        self._item_status.clear()
        self._stats = IndexStats()


# ---------------------------------------------------------------------------
# Source Index
# ---------------------------------------------------------------------------

class SourceIndex:
    """
    Index for fast lookup by knowledge source.

    Tracks which items come from which source, with metadata about
    each source (item count, last update time).
    """

    def __init__(self) -> None:
        self._by_source: Dict[str, Set[str]] = defaultdict(set)
        self._item_source: Dict[str, str] = {}
        self._source_stats: Dict[str, SourceInfo] = {}
        self._stats = IndexStats()
        logger.info("SourceIndex initialized")

    @property
    def stats(self) -> IndexStats:
        return self._stats

    def index_item(self, item: KnowledgeItem) -> None:
        """Add or update an item's source mapping."""
        source = item.metadata.source
        if not source:
            return

        # Remove from old source
        old_source = self._item_source.get(item.id)
        if old_source:
            self._by_source[old_source].discard(item.id)
            if not self._by_source[old_source]:
                del self._by_source[old_source]
                self._source_stats.pop(old_source, None)

        # Add to new source
        self._by_source[source].add(item.id)
        self._item_source[item.id] = source

        # Update source stats
        if source not in self._source_stats:
            self._source_stats[source] = SourceInfo(source=source)
        info = self._source_stats[source]
        info.item_count = len(self._by_source[source])
        info.last_updated = datetime.now(timezone.utc)

        self._stats.total_items = len(self._item_source)
        self._stats.last_update = datetime.now(timezone.utc)

    def remove_item(self, item_id: str) -> bool:
        """Remove an item from the source index."""
        source = self._item_source.pop(item_id, None)
        if source is None:
            return False

        self._by_source[source].discard(item_id)
        if not self._by_source[source]:
            del self._by_source[source]
            self._source_stats.pop(source, None)
        elif source in self._source_stats:
            self._source_stats[source].item_count = len(self._by_source[source])

        self._stats.total_items = len(self._item_source)
        return True

    def get_by_source(self, source: str) -> Set[str]:
        """Get all item IDs from a specific source."""
        return set(self._by_source.get(source, set()))

    def get_sources(self) -> List[SourceInfo]:
        """Return info about all tracked sources."""
        return sorted(
            self._source_stats.values(),
            key=lambda s: s.item_count,
            reverse=True,
        )

    def get_source_count(self, source: str) -> int:
        """Get the number of items from a specific source."""
        return len(self._by_source.get(source, set()))

    def build_from_store(self, store: BaseKnowledgeStore) -> int:
        """Rebuild from a knowledge store."""
        items = store.list_all(limit=100_000)
        for item in items:
            self.index_item(item)
        self._stats.last_rebuild = datetime.now(timezone.utc)
        logger.info("SourceIndex built: %d items, %d sources",
                     len(items), len(self._source_stats))
        return len(items)

    def clear(self) -> None:
        """Clear all source mappings."""
        self._by_source.clear()
        self._item_source.clear()
        self._source_stats.clear()
        self._stats = IndexStats()


@dataclass
class SourceInfo:
    """Metadata about a knowledge source."""

    source: str = ""
    item_count: int = 0
    last_updated: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "item_count": self.item_count,
            "last_updated": self.last_updated.isoformat() if self.last_updated else None,
        }


# ---------------------------------------------------------------------------
# Composite Index Manager
# ---------------------------------------------------------------------------

class KnowledgeIndexer:
    """
    Coordinates all index types and provides a unified indexing interface.

    This is the main entry point for the indexing subsystem. It manages
    the full-text, semantic, category, and source indices as a cohesive unit.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        *,
        embedding_dimensions: int = 384,
    ) -> None:
        self._store = store
        self._full_text = FullTextIndex()
        self._semantic = SemanticIndex(dimensions=embedding_dimensions)
        self._category = CategoryIndex()
        self._source = SourceIndex()
        self._item_hashes: Dict[str, str] = {}
        logger.info("KnowledgeIndexer initialized")

    @property
    def full_text(self) -> FullTextIndex:
        return self._full_text

    @property
    def semantic(self) -> SemanticIndex:
        return self._semantic

    @property
    def category(self) -> CategoryIndex:
        return self._category

    @property
    def source(self) -> SourceIndex:
        return self._source

    def index_item(self, item: KnowledgeItem, *, reindex: bool = False) -> bool:
        """
        Index a single item across all index types.

        Returns True if the item was actually indexed (new or changed).
        """
        content_hash = hashlib.sha256(
            f"{item.title}:{item.content}".encode()
        ).hexdigest()[:16]

        if not reindex and self._item_hashes.get(item.id) == content_hash:
            return False

        self._full_text.index_item(item)
        self._category.index_item(item)
        self._source.index_item(item)
        self._item_hashes[item.id] = content_hash
        return True

    def remove_item(self, item_id: str) -> bool:
        """Remove an item from all indices."""
        self._full_text.remove_item(item_id)
        self._semantic.remove_item(item_id)
        self._category.remove_item(item_id)
        self._source.remove_item(item_id)
        self._item_hashes.pop(item_id, None)
        return True

    def rebuild(self, *, include_semantic: bool = False) -> Dict[str, int]:
        """
        Full rebuild of all indices from the backing store.

        Returns a dict of index name to item count.
        """
        start = time.monotonic()
        items = self._store.list_all(limit=100_000)
        counts: Dict[str, int] = {}

        self._full_text.clear()
        self._category.clear()
        self._source.clear()
        self._item_hashes.clear()

        for item in items:
            self.index_item(item, reindex=True)

        counts["full_text"] = self._full_text.stats.total_items
        counts["category"] = self._category.stats.total_items
        counts["source"] = self._source.stats.total_items

        elapsed = time.monotonic() - start
        logger.info("Index rebuild complete: %d items in %.3fs", len(items), elapsed)
        return counts

    def build_semantic(
        self,
        embed_fn: Callable[[str], List[float]],
    ) -> int:
        """Build the semantic index using a provided embedding function."""
        items = self._store.list_all(limit=100_000)
        return self._semantic.build_from_items(items, embed_fn)

    def get_stats(self) -> Dict[str, Any]:
        """Return combined statistics for all indices."""
        return {
            "full_text": self._full_text.stats.to_dict(),
            "semantic": self._semantic.stats.to_dict(),
            "category": self._category.stats.to_dict(),
            "source": self._source.stats.to_dict(),
            "item_hashes_count": len(self._item_hashes),
        }

    def suggest_terms(self, prefix: str, limit: int = 10) -> List[str]:
        """Auto-suggest from the full-text index."""
        return self._full_text.suggest(prefix, limit)

    def get_tag_cloud(self, limit: int = 50) -> List[Tuple[str, int]]:
        """Get most common tags across all indexed items."""
        counts = self._category.get_tag_counts()
        sorted_tags = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        return sorted_tags[:limit]
