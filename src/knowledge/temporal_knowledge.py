"""
Temporal Knowledge Module

Provides temporal knowledge tracking with versioning, decay, refresh,
and time-based queries. Enables tracking how knowledge evolves over time.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import KnowledgeEntry, KnowledgeType

logger = logging.getLogger(__name__)


class TemporalGranularity(Enum):
    """Granularity for temporal queries."""
    SECOND = "second"
    MINUTE = "minute"
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


class DecayFunction(Enum):
    """Functions for knowledge decay."""
    LINEAR = "linear"
    EXPONENTIAL = "exponential"
    LOGARITHMIC = "logarithmic"
    STEP = "step"
    CUSTOM = "custom"


class VersionChange(Enum):
    """Types of version changes."""
    CREATED = "created"
    UPDATED = "updated"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"
    RESTORED = "restored"
    MERGED = "merged"


@dataclass
class KnowledgeVersion:
    """A version of a knowledge entry."""
    version_id: str
    entry_id: str
    content: str
    metadata: Dict[str, Any]
    confidence: float
    change_type: VersionChange
    change_description: str
    created_at: datetime
    created_by: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version_id": self.version_id,
            "entry_id": self.entry_id,
            "content": self.content,
            "metadata": self.metadata,
            "confidence": self.confidence,
            "change_type": self.change_type.value,
            "change_description": self.change_description,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by
        }


@dataclass
class TemporalEntry:
    """A knowledge entry with temporal metadata."""
    entry: KnowledgeEntry
    versions: List[KnowledgeVersion]
    created_at: datetime
    last_accessed: datetime
    access_count: int = 0
    refresh_count: int = 0
    last_refreshed: Optional[datetime] = None
    expiration_date: Optional[datetime] = None
    is_active: bool = True

    @property
    def current_version(self) -> Optional[KnowledgeVersion]:
        """Get the most recent version."""
        return self.versions[-1] if self.versions else None

    @property
    def age_days(self) -> float:
        """Get age in days since creation."""
        delta = datetime.now() - self.created_at
        return delta.total_seconds() / 86400

    @property
    def staleness_days(self) -> float:
        """Get days since last refresh."""
        if self.last_refreshed:
            delta = datetime.now() - self.last_refreshed
            return delta.total_seconds() / 86400
        return self.age_days

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry_id": self.entry.id,
            "name": self.entry.name,
            "content": self.entry.content,
            "confidence": self.entry.confidence,
            "created_at": self.created_at.isoformat(),
            "last_accessed": self.last_accessed.isoformat(),
            "access_count": self.access_count,
            "refresh_count": self.refresh_count,
            "last_refreshed": self.last_refreshed.isoformat() if self.last_refreshed else None,
            "expiration_date": self.expiration_date.isoformat() if self.expiration_date else None,
            "is_active": self.is_active,
            "version_count": len(self.versions),
            "age_days": self.age_days,
            "staleness_days": self.staleness_days
        }


@dataclass
class TimeRange:
    """A range of time for queries."""
    start: datetime
    end: datetime

    def contains(self, dt: datetime) -> bool:
        return self.start <= dt <= self.end

    def duration(self) -> timedelta:
        return self.end - self.start

    def overlap(self, other: 'TimeRange') -> bool:
        return self.start <= other.end and other.start <= self.end


@dataclass
class TemporalQuery:
    """Query parameters for temporal knowledge."""
    time_range: Optional[TimeRange] = None
    granularity: TemporalGranularity = TemporalGranularity.DAY
    min_confidence: float = 0.0
    max_age_days: Optional[float] = None
    include_deprecated: bool = False
    change_types: Optional[List[VersionChange]] = None
    entry_types: Optional[List[KnowledgeType]] = None


@dataclass
class DecayConfig:
    """Configuration for knowledge decay."""
    function: DecayFunction = DecayFunction.EXPONENTIAL
    half_life_days: float = 30.0
    min_confidence: float = 0.1
    refresh_bonus: float = 0.2
    access_bonus: float = 0.05
    max_refresh_bonus: float = 0.5


@dataclass
class TemporalConfig:
    """Configuration for temporal knowledge."""
    version_limit: int = 100
    auto_version: bool = True
    enable_decay: bool = True
    decay_config: DecayConfig = field(default_factory=DecayConfig)
    default_expiration_days: Optional[float] = 365.0
    enable_refresh: bool = True
    refresh_threshold_days: float = 30.0


class TemporalKnowledge:
    """
    Manages temporal knowledge with versioning, decay, and time-based queries.

    Tracks how knowledge evolves over time, supporting version control,
    automatic decay, and temporal querying capabilities.
    """

    def __init__(self, config: Optional[TemporalConfig] = None):
        """
        Initialize TemporalKnowledge.

        Args:
            config: Temporal configuration. Uses defaults if not provided.
        """
        self.config = config or TemporalConfig()
        self._entries: Dict[str, TemporalEntry] = {}
        self._version_counter: int = 0
        self._decay_callbacks: List[Callable[[str, float], None]] = []
        self._refresh_callbacks: List[Callable[[str], None]] = []
        logger.info("TemporalKnowledge initialized")

    def add_entry(
        self,
        entry: KnowledgeEntry,
        expiration_days: Optional[float] = None,
        created_by: str = "system"
    ) -> str:
        """
        Add a new knowledge entry with temporal tracking.

        Args:
            entry: Knowledge entry to add
            expiration_days: Days until expiration (None for no expiration)
            created_by: Who created the entry

        Returns:
            Version ID of the initial version
        """
        now = datetime.now()

        version = self._create_version(
            entry.id, entry.content, entry.metadata,
            entry.confidence, VersionChange.CREATED,
            "Initial version", created_by
        )

        expiration = None
        if expiration_days:
            expiration = now + timedelta(days=expiration_days)
        elif self.config.default_expiration_days:
            expiration = now + timedelta(
                days=self.config.default_expiration_days
            )

        temporal_entry = TemporalEntry(
            entry=entry,
            versions=[version],
            created_at=now,
            last_accessed=now,
            access_count=1,
            expiration_date=expiration
        )

        self._entries[entry.id] = temporal_entry
        logger.info(
            "Added temporal entry: %s (expires: %s)",
            entry.id, expiration
        )

        return version.version_id

    def update_entry(
        self,
        entry_id: str,
        content: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        confidence: Optional[float] = None,
        change_description: str = "Updated",
        created_by: str = "system"
    ) -> KnowledgeVersion:
        """
        Update a knowledge entry, creating a new version.

        Args:
            entry_id: Entry to update
            content: New content (None to keep current)
            metadata: New metadata (None to keep current)
            confidence: New confidence (None to keep current)
            change_description: Description of changes
            created_by: Who made the update

        Returns:
            New KnowledgeVersion

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]
        current = temporal_entry.current_version

        new_content = content if content is not None else current.content
        new_metadata = metadata if metadata is not None else current.metadata.copy()
        new_confidence = confidence if confidence is not None else current.confidence

        version = self._create_version(
            entry_id, new_content, new_metadata,
            new_confidence, VersionChange.UPDATED,
            change_description, created_by
        )

        temporal_entry.versions.append(version)
        temporal_entry.entry.content = new_content
        temporal_entry.entry.metadata = new_metadata
        temporal_entry.entry.confidence = new_confidence
        temporal_entry.entry.updated_at = datetime.now()

        self._enforce_version_limit(entry_id)

        logger.info(
            "Updated entry %s: version %s",
            entry_id, version.version_id
        )

        return version

    def deprecate_entry(
        self,
        entry_id: str,
        reason: str = "Deprecated",
        created_by: str = "system"
    ) -> KnowledgeVersion:
        """
        Mark an entry as deprecated.

        Args:
            entry_id: Entry to deprecate
            reason: Reason for deprecation
            created_by: Who deprecated it

        Returns:
            New KnowledgeVersion

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]
        temporal_entry.is_active = False

        version = self._create_version(
            entry_id,
            temporal_entry.current_version.content,
            temporal_entry.current_version.metadata.copy(),
            temporal_entry.current_version.confidence,
            VersionChange.DEPRECATED,
            reason,
            created_by
        )

        temporal_entry.versions.append(version)
        logger.info("Deprecated entry: %s", entry_id)

        return version

    def restore_entry(
        self,
        entry_id: str,
        version_id: Optional[str] = None,
        created_by: str = "system"
    ) -> KnowledgeVersion:
        """
        Restore a deprecated or archived entry.

        Args:
            entry_id: Entry to restore
            version_id: Specific version to restore (None for latest active)
            created_by: Who restored it

        Returns:
            New KnowledgeVersion

        Raises:
            KeyError: If entry or version doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]

        if version_id:
            source_version = None
            for v in temporal_entry.versions:
                if v.version_id == version_id:
                    source_version = v
                    break
            if not source_version:
                raise KeyError(f"Version not found: {version_id}")
        else:
            source_version = temporal_entry.current_version

        temporal_entry.is_active = True

        version = self._create_version(
            entry_id,
            source_version.content,
            source_version.metadata.copy(),
            source_version.confidence,
            VersionChange.RESTORED,
            f"Restored from version {source_version.version_id}",
            created_by
        )

        temporal_entry.versions.append(version)
        temporal_entry.entry.content = source_version.content
        temporal_entry.entry.metadata = source_version.metadata.copy()
        temporal_entry.entry.confidence = source_version.confidence

        logger.info("Restored entry: %s", entry_id)

        return version

    def access_entry(self, entry_id: str) -> KnowledgeEntry:
        """
        Record an access to a knowledge entry.

        Args:
            entry_id: Entry being accessed

        Returns:
            The knowledge entry

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]
        temporal_entry.last_accessed = datetime.now()
        temporal_entry.access_count += 1

        return temporal_entry.entry

    def refresh_entry(
        self,
        entry_id: str,
        new_content: Optional[str] = None,
        created_by: str = "system"
    ) -> KnowledgeVersion:
        """
        Refresh a knowledge entry to reset its staleness.

        Args:
            entry_id: Entry to refresh
            new_content: Optional new content
            created_by: Who refreshed it

        Returns:
            New KnowledgeVersion

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]
        temporal_entry.last_refreshed = datetime.now()
        temporal_entry.refresh_count += 1

        if new_content:
            version = self.update_entry(
                entry_id, content=new_content,
                change_description="Refreshed with new content",
                created_by=created_by
            )
        else:
            current = temporal_entry.current_version
            version = self._create_version(
                entry_id, current.content,
                current.metadata.copy(), current.confidence,
                VersionChange.UPDATED, "Refreshed", created_by
            )
            temporal_entry.versions.append(version)

        logger.info("Refreshed entry: %s", entry_id)

        for callback in self._refresh_callbacks:
            try:
                callback(entry_id)
            except Exception as e:
                logger.error("Refresh callback failed: %s", str(e))

        return version

    def get_version_history(
        self,
        entry_id: str,
        limit: Optional[int] = None
    ) -> List[KnowledgeVersion]:
        """
        Get version history for an entry.

        Args:
            entry_id: Entry to get history for
            limit: Maximum versions to return

        Returns:
            List of KnowledgeVersion objects

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        versions = self._entries[entry_id].versions
        if limit:
            versions = versions[-limit:]
        return versions

    def get_version(
        self, entry_id: str, version_id: str
    ) -> Optional[KnowledgeVersion]:
        """
        Get a specific version of an entry.

        Args:
            entry_id: Entry ID
            version_id: Version ID

        Returns:
            KnowledgeVersion if found, None otherwise
        """
        if entry_id not in self._entries:
            return None

        for version in self._entries[entry_id].versions:
            if version.version_id == version_id:
                return version
        return None

    def calculate_decay(
        self, entry_id: str, reference_time: Optional[datetime] = None
    ) -> float:
        """
        Calculate the current decay factor for an entry.

        Args:
            entry_id: Entry to calculate decay for
            reference_time: Time to calculate decay at

        Returns:
            Decay factor between 0.0 and 1.0

        Raises:
            KeyError: If entry doesn't exist
        """
        if entry_id not in self._entries:
            raise KeyError(f"Entry not found: {entry_id}")

        temporal_entry = self._entries[entry_id]
        ref_time = reference_time or datetime.now()

        if not self.config.enable_decay:
            return 1.0

        decay_config = self.config.decay_config
        staleness = temporal_entry.staleness_days

        if decay_config.function == DecayFunction.LINEAR:
            decay = max(
                0.0,
                1.0 - (staleness / (decay_config.half_life_days * 2))
            )
        elif decay_config.function == DecayFunction.EXPONENTIAL:
            import math
            decay = math.exp(
                -0.693 * staleness / decay_config.half_life_days
            )
        elif decay_config.function == DecayFunction.LOGARITHMIC:
            import math
            if staleness <= 0:
                decay = 1.0
            else:
                decay = 1.0 / (1.0 + math.log1p(staleness / decay_config.half_life_days))
        elif decay_config.function == DecayFunction.STEP:
            if staleness <= decay_config.half_life_days:
                decay = 1.0
            elif staleness <= decay_config.half_life_days * 2:
                decay = 0.75
            elif staleness <= decay_config.half_life_days * 4:
                decay = 0.5
            else:
                decay = 0.25
        else:
            decay = 1.0

        access_factor = min(
            decay_config.max_refresh_bonus,
            temporal_entry.access_count * decay_config.access_bonus
        )
        refresh_factor = min(
            decay_config.max_refresh_bonus,
            temporal_entry.refresh_count * decay_config.refresh_bonus
        )

        final_decay = min(1.0, decay + access_factor + refresh_factor)
        final_decay = max(decay_config.min_confidence, final_decay)

        return final_decay

    def apply_decay(self, entry_id: Optional[str] = None) -> Dict[str, float]:
        """
        Apply decay to entries and update confidence scores.

        Args:
            entry_id: Specific entry to apply decay to (None for all)

        Returns:
            Dict mapping entry IDs to their decay factors
        """
        results = {}
        entry_ids = [entry_id] if entry_id else list(self._entries.keys())

        for eid in entry_ids:
            if eid not in self._entries:
                continue

            decay_factor = self.calculate_decay(eid)
            temporal_entry = self._entries[eid]
            original_confidence = temporal_entry.entry.confidence
            new_confidence = max(
                self.config.decay_config.min_confidence,
                original_confidence * decay_factor
            )

            temporal_entry.entry.confidence = new_confidence
            results[eid] = decay_factor

            if decay_factor < 0.5:
                logger.warning(
                    "Entry %s has low decay factor: %.3f",
                    eid, decay_factor
                )

            for callback in self._decay_callbacks:
                try:
                    callback(eid, decay_factor)
                except Exception as e:
                    logger.error("Decay callback failed: %s", str(e))

        logger.info(
            "Applied decay to %d entries", len(results)
        )
        return results

    def query_temporal(
        self, query: TemporalQuery
    ) -> List[TemporalEntry]:
        """
        Query knowledge entries based on temporal criteria.

        Args:
            query: Temporal query parameters

        Returns:
            List of matching TemporalEntry objects
        """
        results = []

        for entry_id, temporal_entry in self._entries.items():
            if not self._matches_temporal_query(temporal_entry, query):
                continue
            results.append(temporal_entry)

        results.sort(
            key=lambda e: e.created_at,
            reverse=True
        )

        if query.max_age_days:
            cutoff = datetime.now() - timedelta(days=query.max_age_days)
            results = [r for r in results if r.created_at >= cutoff]

        return results

    def _matches_temporal_query(
        self, entry: TemporalEntry, query: TemporalQuery
    ) -> bool:
        """Check if an entry matches temporal query criteria."""
        if query.time_range and not query.time_range.contains(entry.created_at):
            return False

        if entry.entry.confidence < query.min_confidence:
            return False

        if not query.include_deprecated and not entry.is_active:
            return False

        if query.change_types:
            has_matching_change = any(
                v.change_type in query.change_types
                for v in entry.versions
            )
            if not has_matching_change:
                return False

        if query.entry_types:
            if entry.entry.type not in query.entry_types:
                return False

        return True

    def get_temporal_statistics(
        self,
        granularity: TemporalGranularity = TemporalGranularity.DAY
    ) -> Dict[str, Any]:
        """
        Get temporal statistics for the knowledge base.

        Args:
            granularity: Time granularity for statistics

        Returns:
            Dictionary with temporal statistics
        """
        total_entries = len(self._entries)
        active_entries = sum(
            1 for e in self._entries.values() if e.is_active
        )
        deprecated_entries = total_entries - active_entries

        ages = [e.age_days for e in self._entries.values()]
        avg_age = sum(ages) / len(ages) if ages else 0
        max_age = max(ages) if ages else 0
        min_age = min(ages) if ages else 0

        total_versions = sum(
            len(e.versions) for e in self._entries.values()
        )
        avg_versions = (
            total_versions / total_entries if total_entries > 0 else 0
        )

        expiring_soon = sum(
            1 for e in self._entries.values()
            if e.expiration_date and
            e.expiration_date - datetime.now() < timedelta(days=30)
        )

        total_accesses = sum(
            e.access_count for e in self._entries.values()
        )

        return {
            "total_entries": total_entries,
            "active_entries": active_entries,
            "deprecated_entries": deprecated_entries,
            "total_versions": total_versions,
            "average_versions_per_entry": avg_versions,
            "age_statistics": {
                "average_days": avg_age,
                "max_days": max_age,
                "min_days": min_age
            },
            "expiring_soon": expiring_soon,
            "total_accesses": total_accesses,
            "decay_config": {
                "function": self.config.decay_config.function.value,
                "half_life_days": self.config.decay_config.half_life_days
            }
        }

    def cleanup_expired(self) -> int:
        """
        Remove expired entries.

        Returns:
            Number of entries removed
        """
        now = datetime.now()
        expired_ids = []

        for entry_id, temporal_entry in self._entries.items():
            if (temporal_entry.expiration_date and
                temporal_entry.expiration_date < now):
                expired_ids.append(entry_id)

        for entry_id in expired_ids:
            del self._entries[entry_id]
            logger.info("Removed expired entry: %s", entry_id)

        if expired_ids:
            logger.info("Cleaned up %d expired entries", len(expired_ids))

        return len(expired_ids)

    def register_decay_callback(
        self, callback: Callable[[str, float], None]
    ) -> None:
        """Register a callback for decay events."""
        self._decay_callbacks.append(callback)

    def register_refresh_callback(
        self, callback: Callable[[str], None]
    ) -> None:
        """Register a callback for refresh events."""
        self._refresh_callbacks.append(callback)

    def _create_version(
        self,
        entry_id: str,
        content: str,
        metadata: Dict[str, Any],
        confidence: float,
        change_type: VersionChange,
        change_description: str,
        created_by: str
    ) -> KnowledgeVersion:
        """Create a new version."""
        self._version_counter += 1
        version_id = f"v{self._version_counter:06d}"

        return KnowledgeVersion(
            version_id=version_id,
            entry_id=entry_id,
            content=content,
            metadata=metadata,
            confidence=confidence,
            change_type=change_type,
            change_description=change_description,
            created_at=datetime.now(),
            created_by=created_by
        )

    def _enforce_version_limit(self, entry_id: str) -> None:
        """Enforce version limit for an entry."""
        temporal_entry = self._entries[entry_id]
        if len(temporal_entry.versions) > self.config.version_limit:
            excess = len(temporal_entry.versions) - self.config.version_limit
            temporal_entry.versions = temporal_entry.versions[excess:]
            logger.debug(
                "Trimmed %d old versions for entry %s",
                excess, entry_id
            )

    def get_entry(self, entry_id: str) -> Optional[TemporalEntry]:
        """Get a temporal entry by ID."""
        return self._entries.get(entry_id)

    def list_entries(
        self,
        active_only: bool = True,
        sorted_by: str = "created_at"
    ) -> List[TemporalEntry]:
        """List all temporal entries."""
        entries = list(self._entries.values())

        if active_only:
            entries = [e for e in entries if e.is_active]

        if sorted_by == "created_at":
            entries.sort(key=lambda e: e.created_at, reverse=True)
        elif sorted_by == "confidence":
            entries.sort(key=lambda e: e.entry.confidence, reverse=True)
        elif sorted_by == "access_count":
            entries.sort(key=lambda e: e.access_count, reverse=True)

        return entries

    def delete_entry(self, entry_id: str) -> bool:
        """
        Delete a temporal entry.

        Args:
            entry_id: Entry to delete

        Returns:
            True if deleted, False if not found
        """
        if entry_id in self._entries:
            del self._entries[entry_id]
            logger.info("Deleted temporal entry: %s", entry_id)
            return True
        return False

    def merge_entries(
        self,
        entry_ids: List[str],
        new_entry: KnowledgeEntry,
        created_by: str = "system"
    ) -> str:
        """
        Merge multiple entries into a new entry.

        Args:
            entry_ids: IDs of entries to merge
            new_entry: New merged entry
            created_by: Who performed the merge

        Returns:
            Version ID of the merged entry
        """
        merged_metadata = {}
        for eid in entry_ids:
            if eid in self._entries:
                temp_entry = self._entries[eid]
                merged_metadata[f"merged_from_{eid}"] = (
                    temp_entry.current_version.version_id
                )
                self.deprecate_entry(
                    eid,
                    reason=f"Merged into {new_entry.id}",
                    created_by=created_by
                )

        new_entry.metadata.update(merged_metadata)
        version_id = self.add_entry(
            new_entry,
            created_by=created_by
        )

        if new_entry.id in self._entries:
            self._entries[new_entry.id].versions[-1] = self._create_version(
                new_entry.id, new_entry.content,
                new_entry.metadata, new_entry.confidence,
                VersionChange.MERGED,
                f"Merged {len(entry_ids)} entries",
                created_by
            )

        logger.info(
            "Merged %d entries into %s",
            len(entry_ids), new_entry.id
        )

        return version_id
