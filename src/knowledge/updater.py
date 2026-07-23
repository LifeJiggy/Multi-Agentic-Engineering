"""
Knowledge update and versioning subsystem.

Provides versioned updates, conflict resolution with multiple merge
strategies, validation on update, change history tracking, and rollback
capabilities.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    TypeVar,
    Union,
)

from .base import (
    BaseKnowledgeStore,
    InMemoryKnowledgeStore,
    KnowledgeError,
    KnowledgeItem,
    KnowledgeMetadata,
    KnowledgeStatus,
    KnowledgeType,
    ValidationError,
    VersionConflictError,
    merge_metadata,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Merge Strategies
# ---------------------------------------------------------------------------

class MergeStrategy(Enum):
    """Strategies for resolving update conflicts."""

    LATEST_WINS = auto()       # Most recent timestamp wins
    HIGHEST_VERSION = auto()   # Highest version number wins
    OVERRIDE = auto()          # Always use incoming data
    KEEP_EXISTING = auto()     # Always keep existing data
    DEEP_MERGE = auto()        # Merge fields individually
    CONTENT_HASH = auto()      # Keep whichever has different content

    def __str__(self) -> str:
        return self.name.lower()


# ---------------------------------------------------------------------------
# Change History
# ---------------------------------------------------------------------------

@dataclass
class ChangeRecord:
    """A single change in the knowledge item history."""

    change_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    item_id: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    change_type: str = "update"  # create, update, delete, rollback, merge
    author: str = "system"
    description: str = ""
    before_snapshot: Optional[Dict[str, Any]] = None
    after_snapshot: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "change_id": self.change_id,
            "item_id": self.item_id,
            "timestamp": self.timestamp.isoformat(),
            "change_type": self.change_type,
            "author": self.author,
            "description": self.description,
            "before_snapshot": self.before_snapshot,
            "after_snapshot": self.after_snapshot,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ChangeRecord:
        def _parse_dt(val: Any) -> datetime:
            if isinstance(val, datetime):
                return val
            if val:
                return datetime.fromisoformat(str(val))
            return datetime.now(timezone.utc)

        return cls(
            change_id=str(data.get("change_id", uuid.uuid4().hex[:12])),
            item_id=str(data.get("item_id", "")),
            timestamp=_parse_dt(data.get("timestamp")),
            change_type=str(data.get("change_type", "update")),
            author=str(data.get("author", "system")),
            description=str(data.get("description", "")),
            before_snapshot=data.get("before_snapshot"),
            after_snapshot=data.get("after_snapshot"),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class ChangeHistory:
    """Complete change history for a knowledge item."""

    item_id: str = ""
    changes: List[ChangeRecord] = field(default_factory=list)

    def add(self, record: ChangeRecord) -> None:
        self.changes.append(record)

    def get_latest(self) -> Optional[ChangeRecord]:
        return self.changes[-1] if self.changes else None

    def get_by_type(self, change_type: str) -> List[ChangeRecord]:
        return [c for c in self.changes if c.change_type == change_type]

    def get_range(
        self,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
    ) -> List[ChangeRecord]:
        result = self.changes
        if start:
            result = [c for c in result if c.timestamp >= start]
        if end:
            result = [c for c in result if c.timestamp <= end]
        return result

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "changes": [c.to_dict() for c in self.changes],
            "count": len(self.changes),
        }


# ---------------------------------------------------------------------------
# Update Validation
# ---------------------------------------------------------------------------

@dataclass
class UpdateValidation:
    """Result of validating an update operation."""

    valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)
        self.valid = False

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)


class UpdateValidator:
    """Validates knowledge items before allowing updates."""

    def __init__(
        self,
        *,
        require_content_change: bool = False,
        max_version_jump: int = 10,
        allowed_status_transitions: Optional[Dict[str, List[str]]] = None,
        custom_validators: Optional[List[Callable[[KnowledgeItem, Optional[KnowledgeItem]], List[str]]]] = None,
    ) -> None:
        self.require_content_change = require_content_change
        self.max_version_jump = max_version_jump
        self._custom_validators = custom_validators or []
        self._allowed_transitions = allowed_status_transitions or {
            "draft": ["validated", "archived"],
            "validated": ["active", "draft", "archived"],
            "active": ["deprecated", "validated"],
            "deprecated": ["archived", "active"],
            "archived": ["draft"],
        }

    def validate(
        self,
        incoming: KnowledgeItem,
        existing: Optional[KnowledgeItem] = None,
    ) -> UpdateValidation:
        """Validate an incoming update against the existing item."""
        result = UpdateValidation()

        # Content change check
        if self.require_content_change and existing:
            if incoming.content_hash == existing.content_hash:
                result.add_warning("No content change detected")

        # Version jump check
        if existing:
            version_diff = incoming.metadata.version - existing.metadata.version
            if version_diff > self.max_version_jump:
                result.add_error(
                    f"Version jump too large: {existing.metadata.version} -> "
                    f"{incoming.metadata.version} (max jump: {self.max_version_jump})"
                )

        # Status transition check
        if existing and incoming.status != existing.status:
            allowed = self._allowed_transitions.get(
                str(existing.status), []
            )
            if str(incoming.status) not in allowed:
                result.add_error(
                    f"Invalid status transition: {existing.status} -> "
                    f"{incoming.status}"
                )

        # Confidence range check
        conf = incoming.metadata.confidence
        if conf < 0.0 or conf > 1.0:
            result.add_error(f"Confidence out of range: {conf}")

        # Content length check
        if len(incoming.content) > 500_000:
            result.add_warning("Content exceeds 500KB")

        # Custom validators
        for validator in self._custom_validators:
            try:
                errors = validator(incoming, existing)
                for err in errors:
                    result.add_error(err)
            except Exception as exc:
                result.add_warning(f"Custom validator error: {exc}")

        return result


# ---------------------------------------------------------------------------
# Conflict Resolution
# ---------------------------------------------------------------------------

class ConflictResolver:
    """
    Resolves version conflicts between incoming and existing knowledge items.

    Supports multiple merge strategies and can be extended with custom
    resolution functions.
    """

    def __init__(
        self,
        strategy: MergeStrategy = MergeStrategy.DEEP_MERGE,
        *,
        custom_resolver: Optional[
            Callable[[KnowledgeItem, KnowledgeItem], KnowledgeItem]
        ] = None,
    ) -> None:
        self._strategy = strategy
        self._custom_resolver = custom_resolver

    @property
    def strategy(self) -> MergeStrategy:
        return self._strategy

    def resolve(
        self,
        incoming: KnowledgeItem,
        existing: KnowledgeItem,
    ) -> KnowledgeItem:
        """
        Resolve a conflict between incoming and existing items.

        Returns the resolved item.
        """
        if self._custom_resolver:
            return self._custom_resolver(incoming, existing)

        if self._strategy == MergeStrategy.LATEST_WINS:
            return self._latest_wins(incoming, existing)
        elif self._strategy == MergeStrategy.HIGHEST_VERSION:
            return self._highest_version(incoming, existing)
        elif self._strategy == MergeStrategy.OVERRIDE:
            return self._override(incoming, existing)
        elif self._strategy == MergeStrategy.KEEP_EXISTING:
            return self._keep_existing(incoming, existing)
        elif self._strategy == MergeStrategy.DEEP_MERGE:
            return self._deep_merge(incoming, existing)
        elif self._strategy == MergeStrategy.CONTENT_HASH:
            return self._content_hash(incoming, existing)
        else:
            return incoming

    def _latest_wins(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        if incoming.metadata.updated_at >= existing.metadata.updated_at:
            return incoming
        return existing

    def _highest_version(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        if incoming.metadata.version >= existing.metadata.version:
            return incoming
        return existing

    def _override(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        return incoming

    def _keep_existing(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        return existing

    def _deep_merge(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        """Merge fields individually, preferring non-empty incoming values."""
        merged = copy.deepcopy(existing)

        # Title: prefer incoming if non-empty
        if incoming.title.strip():
            merged.title = incoming.title

        # Content: prefer incoming if different
        if incoming.content_hash != existing.content_hash:
            merged.content = incoming.content
            merged.content_hash = incoming.content_hash

        # Type: prefer incoming
        merged.knowledge_type = incoming.knowledge_type

        # Status: prefer incoming
        merged.status = incoming.status

        # Relationships: union
        existing_rels = set(merged.relationships)
        incoming_rels = set(incoming.relationships)
        merged.relationships = list(existing_rels | incoming_rels)

        # Metadata: merge using override strategy
        merged.metadata = merge_metadata(
            existing.metadata,
            incoming.metadata,
            strategy="override",
        )
        merged.metadata.version = max(
            existing.metadata.version, incoming.metadata.version
        ) + 1

        return merged

    def _content_hash(self, incoming: KnowledgeItem, existing: KnowledgeItem) -> KnowledgeItem:
        if incoming.content_hash != existing.content_hash:
            return incoming
        return existing


# ---------------------------------------------------------------------------
# Update Result
# ---------------------------------------------------------------------------

@dataclass
class UpdateResult:
    """Result of an update operation."""

    success: bool = True
    item: Optional[KnowledgeItem] = None
    action: str = "updated"  # created, updated, merged, rejected
    validation: Optional[UpdateValidation] = None
    change_record: Optional[ChangeRecord] = None
    conflict_resolved: bool = False
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "item_id": self.item.id if self.item else None,
            "action": self.action,
            "conflict_resolved": self.conflict_resolved,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Knowledge Updater
# ---------------------------------------------------------------------------

class KnowledgeUpdater:
    """
    Manages knowledge item updates with full versioning, validation,
    conflict resolution, and change tracking.

    This is the primary write interface for the knowledge module.
    All modifications to knowledge items should flow through this class
    to ensure consistency and auditability.
    """

    def __init__(
        self,
        store: BaseKnowledgeStore,
        *,
        merge_strategy: MergeStrategy = MergeStrategy.DEEP_MERGE,
        auto_validate: bool = True,
        max_history_per_item: int = 100,
        enable_rollback: bool = True,
    ) -> None:
        self._store = store
        self._merge_strategy = merge_strategy
        self._auto_validate = auto_validate
        self._max_history = max_history_per_item
        self._enable_rollback = enable_rollback

        self._validator = UpdateValidator()
        self._resolver = ConflictResolver(merge_strategy)
        self._history: Dict[str, ChangeHistory] = {}
        self._snapshots: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        logger.info(
            "KnowledgeUpdater initialized (strategy=%s, validate=%s, rollback=%s)",
            merge_strategy, auto_validate, enable_rollback,
        )

    # -- Public API ---------------------------------------------------------

    def create(self, item: KnowledgeItem, *, author: str = "system") -> UpdateResult:
        """Create a new knowledge item."""
        # Check for existing
        existing = self._store.get(item.id)
        if existing is not None:
            return UpdateResult(
                success=False,
                action="rejected",
                error=f"Item already exists: {item.id}",
            )

        # Validate
        if self._auto_validate:
            validation = self._validator.validate(item, None)
            if not validation.valid:
                return UpdateResult(
                    success=False,
                    action="rejected",
                    validation=validation,
                    error="; ".join(validation.errors),
                )
        else:
            validation = UpdateValidation()

        # Set initial state
        item.metadata.version = 1
        item.metadata.created_at = datetime.now(timezone.utc)
        item.metadata.updated_at = datetime.now(timezone.utc)

        # Store
        self._store.put(item)

        # Record change
        record = ChangeRecord(
            item_id=item.id,
            change_type="create",
            author=author,
            description=f"Created item: {item.title}",
            after_snapshot=item.to_dict(),
        )
        self._record_change(item.id, record)

        logger.info("Created knowledge item: %s", item.id)
        return UpdateResult(
            success=True,
            item=item,
            action="created",
            validation=validation,
            change_record=record,
        )

    def update(
        self,
        incoming: KnowledgeItem,
        *,
        author: str = "system",
        force: bool = False,
    ) -> UpdateResult:
        """Update an existing knowledge item with conflict resolution."""
        existing = self._store.get(incoming.id)
        if existing is None:
            return self.create(incoming, author=author)

        # Version conflict check
        conflict_resolved = False
        if (not force and
                incoming.metadata.version != existing.metadata.version + 1):
            # Attempt conflict resolution
            try:
                resolved = self._resolver.resolve(incoming, existing)
                conflict_resolved = True
                incoming = resolved
            except Exception as exc:
                return UpdateResult(
                    success=False,
                    action="rejected",
                    error=f"Conflict resolution failed: {exc}",
                )

        # Validate
        if self._auto_validate:
            validation = self._validator.validate(incoming, existing)
            if not validation.valid:
                return UpdateResult(
                    success=False,
                    action="rejected",
                    validation=validation,
                    conflict_resolved=conflict_resolved,
                    error="; ".join(validation.errors),
                )
        else:
            validation = UpdateValidation()

        # Snapshot before update
        before_snapshot = existing.to_dict()

        # Update version and timestamp
        incoming.metadata.version = existing.metadata.version + 1
        incoming.metadata.updated_at = datetime.now(timezone.utc)
        incoming.metadata.created_at = existing.metadata.created_at

        # Store
        self._store.put(incoming)

        # Record change
        record = ChangeRecord(
            item_id=incoming.id,
            change_type="merge" if conflict_resolved else "update",
            author=author,
            description=f"Updated item v{existing.metadata.version} -> v{incoming.metadata.version}",
            before_snapshot=before_snapshot,
            after_snapshot=incoming.to_dict(),
            metadata={"conflict_resolved": conflict_resolved},
        )
        self._record_change(incoming.id, record)

        # Save snapshot for rollback
        self._save_snapshot(incoming.id, before_snapshot)

        action = "merged" if conflict_resolved else "updated"
        logger.info(
            "%s knowledge item: %s (v%d -> v%d)",
            action.capitalize(), incoming.id,
            existing.metadata.version, incoming.metadata.version,
        )

        return UpdateResult(
            success=True,
            item=incoming,
            action=action,
            validation=validation,
            change_record=record,
            conflict_resolved=conflict_resolved,
        )

    def delete(
        self,
        item_id: str,
        *,
        author: str = "system",
        soft_delete: bool = True,
    ) -> UpdateResult:
        """Delete a knowledge item (soft or hard)."""
        existing = self._store.get(item_id)
        if existing is None:
            return UpdateResult(
                success=False,
                action="rejected",
                error=f"Item not found: {item_id}",
            )

        before_snapshot = existing.to_dict()

        if soft_delete:
            existing.status = KnowledgeStatus.ARCHIVED
            existing.metadata.updated_at = datetime.now(timezone.utc)
            self._store.put(existing)
            action = "archived"
        else:
            self._store.delete(item_id)
            action = "deleted"

        record = ChangeRecord(
            item_id=item_id,
            change_type="delete",
            author=author,
            description=f"{'Archived' if soft_delete else 'Deleted'} item",
            before_snapshot=before_snapshot,
        )
        self._record_change(item_id, record)

        logger.info("%s knowledge item: %s", action.capitalize(), item_id)
        return UpdateResult(
            success=True,
            item=existing if soft_delete else None,
            action=action,
            change_record=record,
        )

    def rollback(
        self,
        item_id: str,
        *,
        to_version: Optional[int] = None,
        author: str = "system",
    ) -> UpdateResult:
        """Rollback an item to a previous version."""
        if not self._enable_rollback:
            return UpdateResult(
                success=False,
                action="rejected",
                error="Rollback is disabled",
            )

        snapshots = self._snapshots.get(item_id, [])
        if not snapshots:
            return UpdateResult(
                success=False,
                action="rejected",
                error=f"No snapshots available for rollback: {item_id}",
            )

        # Find target snapshot
        target_snapshot = None
        if to_version is not None:
            for snap in reversed(snapshots):
                ver = snap.get("metadata", {}).get("version", 0)
                if ver == to_version:
                    target_snapshot = snap
                    break
            if target_snapshot is None:
                return UpdateResult(
                    success=False,
                    action="rejected",
                    error=f"Version {to_version} not found in snapshots",
                )
        else:
            target_snapshot = snapshots[-1]

        # Restore from snapshot
        current = self._store.get(item_id)
        before_snapshot = current.to_dict() if current else None

        restored = KnowledgeItem.from_dict(target_snapshot)
        restored.metadata.version = (current.metadata.version if current else 0) + 1
        restored.metadata.updated_at = datetime.now(timezone.utc)

        self._store.put(restored)

        record = ChangeRecord(
            item_id=item_id,
            change_type="rollback",
            author=author,
            description=f"Rolled back to v{target_snapshot.get('metadata', {}).get('version', '?')}",
            before_snapshot=before_snapshot,
            after_snapshot=restored.to_dict(),
        )
        self._record_change(item_id, record)

        logger.info("Rolled back item %s to snapshot", item_id)
        return UpdateResult(
            success=True,
            item=restored,
            action="rollback",
            change_record=record,
        )

    def batch_update(
        self,
        items: Sequence[KnowledgeItem],
        *,
        author: str = "system",
        on_conflict: str = "resolve",  # resolve, skip, raise
    ) -> List[UpdateResult]:
        """Update multiple items in a batch."""
        results: List[UpdateResult] = []
        for item in items:
            existing = self._store.get(item.id)
            if existing is not None:
                result = self.update(item, author=author)
            else:
                result = self.create(item, author=author)

            if not result.success and on_conflict == "raise":
                raise KnowledgeError(
                    f"Batch update failed for {item.id}: {result.error}"
                )
            elif not result.success and on_conflict == "skip":
                continue

            results.append(result)

        logger.info(
            "Batch update complete: %d/%d succeeded",
            sum(1 for r in results if r.success), len(items),
        )
        return results

    def update_metadata(
        self,
        item_id: str,
        *,
        tags: Optional[List[str]] = None,
        confidence: Optional[float] = None,
        author: str = "system",
        **custom_fields: Any,
    ) -> UpdateResult:
        """Update only metadata fields of an item."""
        item = self._store.get(item_id)
        if item is None:
            return UpdateResult(
                success=False,
                action="rejected",
                error=f"Item not found: {item_id}",
            )

        if tags is not None:
            item.metadata.tags = tags
        if confidence is not None:
            item.metadata.confidence = confidence
        for key, value in custom_fields.items():
            item.metadata.custom[key] = value

        return self.update(item, author=author)

    # -- History & Query ----------------------------------------------------

    def get_history(self, item_id: str) -> ChangeHistory:
        """Get the change history for an item."""
        return self._history.get(item_id, ChangeHistory(item_id=item_id))

    def get_history_summary(self, item_id: str) -> Dict[str, Any]:
        """Get a summary of changes for an item."""
        history = self.get_history(item_id)
        type_counts: Dict[str, int] = defaultdict(int)
        for change in history.changes:
            type_counts[change.change_type] += 1

        return {
            "item_id": item_id,
            "total_changes": len(history.changes),
            "change_types": dict(type_counts),
            "first_change": (
                history.changes[0].timestamp.isoformat() if history.changes else None
            ),
            "last_change": (
                history.changes[-1].timestamp.isoformat() if history.changes else None
            ),
        }

    def get_recent_changes(
        self,
        *,
        limit: int = 50,
        change_type: Optional[str] = None,
        author: Optional[str] = None,
    ) -> List[ChangeRecord]:
        """Get recent changes across all items."""
        all_changes: List[ChangeRecord] = []
        for history in self._history.values():
            all_changes.extend(history.changes)

        if change_type:
            all_changes = [c for c in all_changes if c.change_type == change_type]
        if author:
            all_changes = [c for c in all_changes if c.author == author]

        all_changes.sort(key=lambda c: c.timestamp, reverse=True)
        return all_changes[:limit]

    def get_item_versions(self, item_id: str) -> List[Dict[str, Any]]:
        """Get all stored version snapshots for an item."""
        snapshots = self._snapshots.get(item_id, [])
        return [
            {
                "version": snap.get("metadata", {}).get("version", 0),
                "content_hash": snap.get("content_hash", ""),
                "updated_at": snap.get("metadata", {}).get("updated_at", ""),
            }
            for snap in snapshots
        ]

    # -- Internal Helpers ---------------------------------------------------

    def _record_change(self, item_id: str, record: ChangeRecord) -> None:
        """Record a change in the history."""
        if item_id not in self._history:
            self._history[item_id] = ChangeHistory(item_id=item_id)

        history = self._history[item_id]
        history.add(record)

        # Trim history if too long
        if len(history.changes) > self._max_history:
            history.changes = history.changes[-self._max_history:]

    def _save_snapshot(self, item_id: str, snapshot: Dict[str, Any]) -> None:
        """Save a version snapshot for potential rollback."""
        snapshots = self._snapshots[item_id]
        snapshots.append(snapshot)
        # Keep last 20 snapshots
        if len(snapshots) > 20:
            self._snapshots[item_id] = snapshots[-20:]

    def set_merge_strategy(self, strategy: MergeStrategy) -> None:
        """Change the conflict resolution strategy."""
        self._merge_strategy = strategy
        self._resolver = ConflictResolver(strategy)
        logger.info("Merge strategy changed to: %s", strategy)

    def set_validator(self, validator: UpdateValidator) -> None:
        """Replace the update validator."""
        self._validator = validator
        logger.info("Update validator replaced")

    def get_stats(self) -> Dict[str, Any]:
        """Return update subsystem statistics."""
        total_changes = sum(len(h.changes) for h in self._history.values())
        return {
            "tracked_items": len(self._history),
            "total_changes": total_changes,
            "snapshots_stored": sum(len(s) for s in self._snapshots.values()),
            "merge_strategy": str(self._merge_strategy),
            "auto_validate": self._auto_validate,
            "rollback_enabled": self._enable_rollback,
        }
