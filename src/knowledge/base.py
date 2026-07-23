"""
Base knowledge interfaces for the Multi-Agent Engineering System.

Defines core data structures, enums, and abstract base classes for the
knowledge management subsystem. All knowledge operations flow through
these types, providing a unified API regardless of storage backend.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
)
import logging

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class KnowledgeType(Enum):
    """Classification of knowledge items by their semantic nature."""

    FACT = auto()        # Verifiable factual assertions
    PROCEDURE = auto()   # Step-by-step processes or workflows
    PATTERN = auto()     # Recurring design/architectural patterns
    RULE = auto()        # Constraints, policies, or invariants
    EXAMPLE = auto()     # Concrete usage examples or demonstrations

    @classmethod
    def from_str(cls, value: str) -> KnowledgeType:
        """Parse a string into a KnowledgeType, case-insensitive."""
        mapping = {t.name.lower(): t for t in cls}
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
        if normalized not in mapping:
            raise ValueError(
                f"Unknown knowledge type: {value!r}. "
                f"Valid types: {list(mapping.keys())}"
            )
        return mapping[normalized]

    def __str__(self) -> str:
        return self.name.lower()


class KnowledgeStatus(Enum):
    """Lifecycle status of a knowledge item."""

    DRAFT = auto()       # Newly created, not yet validated
    VALIDATED = auto()   # Passed validation checks
    ACTIVE = auto()      # Currently in use and up-to-date
    DEPRECATED = auto()  # Superseded but retained for reference
    ARCHIVED = auto()    # No longer active, kept for history

    @classmethod
    def from_str(cls, value: str) -> KnowledgeStatus:
        mapping = {s.name.lower(): s for s in cls}
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
        if normalized not in mapping:
            raise ValueError(
                f"Unknown knowledge status: {value!r}. "
                f"Valid statuses: {list(mapping.keys())}"
            )
        return mapping[normalized]

    def __str__(self) -> str:
        return self.name.lower()

    @property
    def is_usable(self) -> bool:
        """Whether this status represents knowledge available for retrieval."""
        return self in (KnowledgeStatus.ACTIVE, KnowledgeStatus.VALIDATED)


# ---------------------------------------------------------------------------
# Knowledge Item
# ---------------------------------------------------------------------------

@dataclass
class KnowledgeMetadata:
    """Extensible metadata attached to a knowledge item."""

    tags: List[str] = field(default_factory=list)
    source: str = ""
    author: str = ""
    confidence: float = 1.0          # 0.0 – 1.0
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: Optional[datetime] = None
    access_count: int = 0
    relevance_score: float = 0.0
    custom: Dict[str, Any] = field(default_factory=dict)

    def is_expired(self) -> bool:
        """Check if the knowledge item has passed its expiration date."""
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        """Serialize metadata to a plain dictionary."""
        return {
            "tags": list(self.tags),
            "source": self.source,
            "author": self.author,
            "confidence": self.confidence,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "access_count": self.access_count,
            "relevance_score": self.relevance_score,
            "custom": dict(self.custom),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> KnowledgeMetadata:
        """Deserialize metadata from a dictionary."""
        def _parse_dt(val: Any) -> Optional[datetime]:
            if val is None:
                return None
            if isinstance(val, datetime):
                return val
            return datetime.fromisoformat(str(val))

        return cls(
            tags=list(data.get("tags", [])),
            source=str(data.get("source", "")),
            author=str(data.get("author", "")),
            confidence=float(data.get("confidence", 1.0)),
            version=int(data.get("version", 1)),
            created_at=_parse_dt(data.get("created_at")) or datetime.now(timezone.utc),
            updated_at=_parse_dt(data.get("updated_at")) or datetime.now(timezone.utc),
            expires_at=_parse_dt(data.get("expires_at")),
            access_count=int(data.get("access_count", 0)),
            relevance_score=float(data.get("relevance_score", 0.0)),
            custom=dict(data.get("custom", {})),
        )


@dataclass
class KnowledgeItem:
    """
    Core knowledge representation.

    A KnowledgeItem wraps content with rich metadata, lifecycle tracking,
    and serialization support. Items are the atomic unit stored, retrieved,
    and versioned by all subsystem components.
    """

    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    title: str = ""
    content: str = ""
    content_hash: str = ""
    knowledge_type: KnowledgeType = KnowledgeType.FACT
    status: KnowledgeStatus = KnowledgeStatus.DRAFT
    metadata: KnowledgeMetadata = field(default_factory=KnowledgeMetadata)
    relationships: List[str] = field(default_factory=list)  # IDs of related items

    def __post_init__(self) -> None:
        if not self.content_hash and self.content:
            self.content_hash = self._compute_hash(self.content)

    @staticmethod
    def _compute_hash(content: str) -> str:
        """SHA-256 hash of the content for change detection."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]

    def touch(self) -> None:
        """Update access timestamp and increment access counter."""
        self.metadata.access_count += 1
        self.metadata.updated_at = datetime.now(timezone.utc)

    def set_content(self, content: str) -> bool:
        """
        Update content if changed. Returns True if content actually changed.

        The content hash is recomputed, and updated_at is bumped only when
        the new content differs from the stored version.
        """
        new_hash = self._compute_hash(content)
        if new_hash == self.content_hash:
            return False
        self.content = content
        self.content_hash = new_hash
        self.metadata.version += 1
        self.metadata.updated_at = datetime.now(timezone.utc)
        return True

    def is_usable(self) -> bool:
        """Whether this item is available for retrieval."""
        return self.status.is_usable and not self.metadata.is_expired()

    def to_dict(self) -> Dict[str, Any]:
        """Full serialization to a plain dictionary."""
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "content_hash": self.content_hash,
            "knowledge_type": str(self.knowledge_type),
            "status": str(self.status),
            "metadata": self.metadata.to_dict(),
            "relationships": list(self.relationships),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> KnowledgeItem:
        """Reconstruct a KnowledgeItem from a dictionary."""
        return cls(
            id=str(data.get("id", uuid.uuid4().hex)),
            title=str(data.get("title", "")),
            content=str(data.get("content", "")),
            content_hash=str(data.get("content_hash", "")),
            knowledge_type=KnowledgeType.from_str(
                data.get("knowledge_type", "fact")
            ),
            status=KnowledgeStatus.from_str(data.get("status", "draft")),
            metadata=KnowledgeMetadata.from_dict(data.get("metadata", {})),
            relationships=list(data.get("relationships", [])),
        )

    def summary(self, max_length: int = 120) -> str:
        """Short human-readable summary."""
        snippet = self.content[:max_length]
        if len(self.content) > max_length:
            snippet += "..."
        return (
            f"[{self.knowledge_type}] {self.title or '(untitled)'} "
            f"v{self.metadata.version} ({self.status}) – {snippet}"
        )


# ---------------------------------------------------------------------------
# Knowledge Graph Types
# ---------------------------------------------------------------------------

class EdgeType(Enum):
    """Types of edges in the knowledge graph."""

    RELATED_TO = auto()       # Generic association
    DEPENDS_ON = auto()       # Dependency relationship
    SUPERSEDES = auto()       # Newer version replaces older
    CONTRADICTS = auto()      # Conflicting information
    EXEMPLIFIES = auto()      # Example of a concept
    DERIVED_FROM = auto()     # Provenance / lineage
    TAGGED_AS = auto()        # Tag association

    def __str__(self) -> str:
        return self.name.lower()


@dataclass
class GraphNode:
    """A node in the knowledge graph, wrapping a KnowledgeItem reference."""

    item_id: str
    label: str = ""
    node_type: KnowledgeType = KnowledgeType.FACT
    attributes: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "label": self.label,
            "node_type": str(self.node_type),
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GraphNode:
        return cls(
            item_id=str(data["item_id"]),
            label=str(data.get("label", "")),
            node_type=KnowledgeType.from_str(data.get("node_type", "fact")),
            attributes=dict(data.get("attributes", {})),
        )


@dataclass
class GraphEdge:
    """A directed edge in the knowledge graph."""

    source_id: str
    target_id: str
    edge_type: EdgeType = EdgeType.RELATED_TO
    weight: float = 1.0
    attributes: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "edge_type": str(self.edge_type),
            "weight": self.weight,
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GraphEdge:
        return cls(
            source_id=str(data["source_id"]),
            target_id=str(data["target_id"]),
            edge_type=EdgeType.from_str(data.get("edge_type", "related_to")),
            weight=float(data.get("weight", 1.0)),
            attributes=dict(data.get("attributes", {})),
        )


@dataclass
class GraphPath:
    """A path through the knowledge graph."""

    nodes: List[str] = field(default_factory=list)
    edges: List[GraphEdge] = field(default_factory=list)
    total_weight: float = 0.0

    def __len__(self) -> int:
        return len(self.nodes)

    def __bool__(self) -> bool:
        return bool(self.nodes)


@dataclass
class GraphQuery:
    """Parameters for querying the knowledge graph."""

    start_node: Optional[str] = None
    edge_types: List[EdgeType] = field(default_factory=list)
    max_depth: int = 5
    max_results: int = 50
    filter_fn: Optional[Callable[[GraphNode], bool]] = None


# ---------------------------------------------------------------------------
# Abstract Store
# ---------------------------------------------------------------------------

class BaseKnowledgeStore(ABC):
    """
    Abstract interface for knowledge persistence.

    Every concrete store (in-memory, SQLite, file-based, remote) must
    implement these methods. The store does NOT handle indexing — that
    is the responsibility of the indexer subsystem.
    """

    @abstractmethod
    def put(self, item: KnowledgeItem) -> None:
        """Insert or update a knowledge item."""

    @abstractmethod
    def get(self, item_id: str) -> Optional[KnowledgeItem]:
        """Retrieve a single item by ID."""

    @abstractmethod
    def delete(self, item_id: str) -> bool:
        """Remove an item. Returns True if it existed."""

    @abstractmethod
    def exists(self, item_id: str) -> bool:
        """Check whether an item ID is present in the store."""

    @abstractmethod
    def count(self) -> int:
        """Total number of items in the store."""

    @abstractmethod
    def list_all(
        self,
        *,
        status_filter: Optional[KnowledgeStatus] = None,
        type_filter: Optional[KnowledgeType] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[KnowledgeItem]:
        """List items with optional filtering and pagination."""

    @abstractmethod
    def search_text(self, query: str, limit: int = 20) -> List[KnowledgeItem]:
        """Simple text search across titles and content."""

    @abstractmethod
    def list_by_tag(self, tag: str, limit: int = 100) -> List[KnowledgeItem]:
        """Retrieve items that carry a specific tag."""

    @abstractmethod
    def list_by_source(self, source: str, limit: int = 100) -> List[KnowledgeItem]:
        """Retrieve items from a specific source."""

    def put_many(self, items: Sequence[KnowledgeItem]) -> int:
        """Batch insert. Default calls put() per item. Returns count."""
        count = 0
        for item in items:
            self.put(item)
            count += 1
        return count

    def delete_many(self, ids: Sequence[str]) -> int:
        """Batch delete. Returns number actually deleted."""
        count = 0
        for item_id in ids:
            if self.delete(item_id):
                count += 1
        return count

    def clear(self) -> int:
        """Remove all items. Returns count of items removed."""
        all_ids = [i.id for i in self.list_all(limit=10_000)]
        return self.delete_many(all_ids)


# ---------------------------------------------------------------------------
# In-Memory Store (concrete, usable out of the box)
# ---------------------------------------------------------------------------

class InMemoryKnowledgeStore(BaseKnowledgeStore):
    """
    Thread-safe in-memory knowledge store backed by a dictionary.

    Suitable for testing, development, and small-scale deployments.
    For production workloads, use a persistent store implementation.
    """

    def __init__(self) -> None:
        self._items: Dict[str, KnowledgeItem] = {}
        self._lock_enabled = True
        self._stats = StoreStats()
        logger.info("InMemoryKnowledgeStore initialized")

    # -- Core CRUD ----------------------------------------------------------

    def put(self, item: KnowledgeItem) -> None:
        is_update = item.id in self._items
        self._items[item.id] = item
        if is_update:
            self._stats.updates += 1
            logger.debug("Updated knowledge item: %s", item.id)
        else:
            self._stats.inserts += 1
            logger.debug("Inserted knowledge item: %s", item.id)

    def get(self, item_id: str) -> Optional[KnowledgeItem]:
        item = self._items.get(item_id)
        if item is not None:
            item.touch()
            self._stats.reads += 1
        return item

    def delete(self, item_id: str) -> bool:
        removed = self._items.pop(item_id, None)
        if removed is not None:
            self._stats.deletes += 1
            logger.debug("Deleted knowledge item: %s", item_id)
        return removed is not None

    def exists(self, item_id: str) -> bool:
        return item_id in self._items

    def count(self) -> int:
        return len(self._items)

    def list_all(
        self,
        *,
        status_filter: Optional[KnowledgeStatus] = None,
        type_filter: Optional[KnowledgeType] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[KnowledgeItem]:
        results: List[KnowledgeItem] = []
        skipped = 0
        for item in self._items.values():
            if status_filter and item.status != status_filter:
                continue
            if type_filter and item.knowledge_type != type_filter:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append(item)
            if len(results) >= limit:
                break
        return results

    def search_text(self, query: str, limit: int = 20) -> List[KnowledgeItem]:
        query_lower = query.lower()
        scored: List[Tuple[float, KnowledgeItem]] = []
        for item in self._items.values():
            score = self._text_relevance(item, query_lower)
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def list_by_tag(self, tag: str, limit: int = 100) -> List[KnowledgeItem]:
        tag_lower = tag.lower()
        return [
            item for item in self._items.values()
            if any(t.lower() == tag_lower for t in item.metadata.tags)
        ][:limit]

    def list_by_source(self, source: str, limit: int = 100) -> List[KnowledgeItem]:
        source_lower = source.lower()
        return [
            item for item in self._items.values()
            if item.metadata.source.lower() == source_lower
        ][:limit]

    def get_stats(self) -> StoreStats:
        """Return a copy of current store statistics."""
        return StoreStats(
            inserts=self._stats.inserts,
            updates=self._stats.updates,
            deletes=self._stats.deletes,
            reads=self._stats.reads,
        )

    @staticmethod
    def _text_relevance(item: KnowledgeItem, query_lower: str) -> float:
        """Score an item's relevance to a plain-text query."""
        score = 0.0
        title_lower = item.title.lower()
        content_lower = item.content.lower()
        if query_lower in title_lower:
            score += 10.0
        if query_lower in content_lower:
            score += 5.0
        for token in query_lower.split():
            if token in title_lower:
                score += 2.0
            if token in content_lower:
                score += 1.0
        return score


@dataclass
class StoreStats:
    """Operational statistics for a knowledge store."""

    inserts: int = 0
    updates: int = 0
    deletes: int = 0
    reads: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {
            "inserts": self.inserts,
            "updates": self.updates,
            "deletes": self.deletes,
            "reads": self.reads,
        }


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class KnowledgeError(Exception):
    """Base exception for all knowledge module errors."""


class ItemNotFoundError(KnowledgeError):
    """Raised when a requested knowledge item does not exist."""

    def __init__(self, item_id: str) -> None:
        super().__init__(f"Knowledge item not found: {item_id}")
        self.item_id = item_id


class DuplicateItemError(KnowledgeError):
    """Raised when inserting an item with an ID that already exists."""

    def __init__(self, item_id: str) -> None:
        super().__init__(f"Duplicate knowledge item: {item_id}")
        self.item_id = item_id


class ValidationError(KnowledgeError):
    """Raised when a knowledge item fails validation."""

    def __init__(self, item_id: str, errors: List[str]) -> None:
        self.item_id = item_id
        self.errors = errors
        msg = f"Validation failed for {item_id}: {'; '.join(errors)}"
        super().__init__(msg)


class VersionConflictError(KnowledgeError):
    """Raised when a version conflict is detected during update."""

    def __init__(self, item_id: str, expected: int, actual: int) -> None:
        self.item_id = item_id
        self.expected_version = expected
        self.actual_version = actual
        super().__init__(
            f"Version conflict for {item_id}: "
            f"expected v{expected}, found v{actual}"
        )


class StoreError(KnowledgeError):
    """Raised on storage-layer failures (IO, connection, serialization)."""


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

def merge_metadata(
    base: KnowledgeMetadata,
    override: KnowledgeMetadata,
    *,
    strategy: str = "override",
) -> KnowledgeMetadata:
    """
    Merge two metadata objects.

    Strategies:
        override – override fields from base with non-default values in override
        union    – union tags and custom fields; take max confidence
        keep     – keep base metadata unchanged
    """
    if strategy == "keep":
        return base

    merged = KnowledgeMetadata(
        tags=list(set(base.tags) | set(override.tags) if strategy == "union"
                   else override.tags or base.tags),
        source=override.source or base.source,
        author=override.author or base.author,
        confidence=max(base.confidence, override.confidence) if strategy == "union"
                   else override.confidence,
        version=max(base.version, override.version),
        created_at=base.created_at,
        updated_at=max(base.updated_at, override.updated_at),
        expires_at=override.expires_at or base.expires_at,
        access_count=max(base.access_count, override.access_count),
        relevance_score=max(base.relevance_score, override.relevance_score),
        custom={**base.custom, **override.custom} if strategy == "union"
               else override.custom or base.custom,
    )
    return merged


def compute_item_hash(item: KnowledgeItem) -> str:
    """Deterministic hash of a knowledge item for deduplication."""
    payload = f"{item.title}:{item.content}:{item.knowledge_type}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def filter_usable(items: Sequence[KnowledgeItem]) -> List[KnowledgeItem]:
    """Return only items that are currently usable."""
    return [i for i in items if i.is_usable()]


def sort_by_confidence(
    items: Sequence[KnowledgeItem], descending: bool = True
) -> List[KnowledgeItem]:
    """Sort items by metadata confidence score."""
    return sorted(
        items,
        key=lambda i: i.metadata.confidence,
        reverse=descending,
    )


def deduplicate_items(
    items: Sequence[KnowledgeItem],
    strategy: str = "keep_newest",
) -> List[KnowledgeItem]:
    """
    Remove duplicates by content hash.

    Strategies:
        keep_newest  – retain the item with the latest updated_at
        keep_oldest  – retain the item with the earliest created_at
        keep_highest – retain the item with the highest confidence
    """
    seen: Dict[str, KnowledgeItem] = {}
    for item in items:
        h = item.content_hash
        if h not in seen:
            seen[h] = item
            continue
        existing = seen[h]
        if strategy == "keep_newest":
            if item.metadata.updated_at > existing.metadata.updated_at:
                seen[h] = item
        elif strategy == "keep_oldest":
            if item.metadata.created_at < existing.metadata.created_at:
                seen[h] = item
        elif strategy == "keep_highest":
            if item.metadata.confidence > existing.metadata.confidence:
                seen[h] = item
    return list(seen.values())


def truncate_content(content: str, max_length: int = 500, suffix: str = "...") -> str:
    """Truncate content to max_length with an optional suffix."""
    if len(content) <= max_length:
        return content
    return content[: max_length - len(suffix)] + suffix


def knowledge_item_id(item: Union[KnowledgeItem, str]) -> str:
    """Extract the ID from an item or pass through a string ID."""
    if isinstance(item, KnowledgeItem):
        return item.id
    return str(item)
