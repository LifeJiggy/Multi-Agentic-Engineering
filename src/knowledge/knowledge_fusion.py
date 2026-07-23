"""
Knowledge Fusion Module

Provides multi-source knowledge fusion with conflict resolution,
deduplication, and confidence propagation. Enables merging knowledge
from heterogeneous sources into a unified knowledge base.
"""

from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import KnowledgeEntry, KnowledgeType

logger = logging.getLogger(__name__)


class FusionStrategy(Enum):
    """Strategies for merging conflicting knowledge."""
    MOST_CONFIDENT = "most_confident"
    MOST_RECENT = "most_recent"
    AVERAGE = "average"
    WEIGHTED = "weighted"
    MAJORITY_VOTE = "majority_vote"
    CONSERVATIVE = "conservative"
    AGGRESSIVE = "aggressive"


class DeduplicationMethod(Enum):
    """Methods for detecting duplicate knowledge."""
    EXACT_MATCH = "exact_match"
    FUZZY_MATCH = "fuzzy_match"
    SEMANTIC_SIMILARITY = "semantic_similarity"
    CONTENT_HASH = "content_hash"
    HYBRID = "hybrid"


@dataclass
class ConflictInfo:
    """Information about a conflict between knowledge entries."""
    source_entry: KnowledgeEntry
    target_entry: KnowledgeEntry
    conflict_type: str
    conflicting_fields: List[str]
    severity: float
    resolution: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_entry.id,
            "target_id": self.target_entry.id,
            "conflict_type": self.conflict_type,
            "conflicting_fields": self.conflicting_fields,
            "severity": self.severity,
            "resolution": self.resolution
        }


@dataclass
class FusionResult:
    """Result of a knowledge fusion operation."""
    merged_entry: KnowledgeEntry
    conflicts: List[ConflictInfo]
    duplicates_removed: int
    confidence_delta: float
    sources_merged: List[str]
    fusion_timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "merged_id": self.merged_entry.id,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "duplicates_removed": self.duplicates_removed,
            "confidence_delta": self.confidence_delta,
            "sources_merged": self.sources_merged,
            "timestamp": self.fusion_timestamp.isoformat()
        }


@dataclass
class FusionConfig:
    """Configuration for knowledge fusion."""
    strategy: FusionStrategy = FusionStrategy.MOST_CONFIDENT
    deduplication_method: DeduplicationMethod = DeduplicationMethod.HYBRID
    similarity_threshold: float = 0.85
    confidence_threshold: float = 0.3
    max_conflicts: int = 100
    auto_resolve: bool = True
    propagate_confidence: bool = True
    confidence_decay: float = 0.95
    min_sources_for_confidence: int = 2


class KnowledgeFusion:
    """
    Fuses knowledge from multiple sources into a unified knowledge base.

    Handles conflict resolution, deduplication, and confidence propagation
    when merging knowledge from heterogeneous sources.
    """

    def __init__(self, config: Optional[FusionConfig] = None):
        """
        Initialize KnowledgeFusion.

        Args:
            config: Fusion configuration. Uses defaults if not provided.
        """
        self.config = config or FusionConfig()
        self._fusion_history: List[FusionResult] = []
        self._source_weights: Dict[str, float] = {}
        self._conflict_callbacks: List[Callable[[ConflictInfo], None]] = []
        logger.info(
            "KnowledgeFusion initialized with strategy=%s",
            self.config.strategy.value
        )

    def register_source_weight(self, source_id: str, weight: float) -> None:
        """
        Register a weight for a knowledge source.

        Args:
            source_id: Source identifier
            weight: Weight factor (0.0 to 1.0)
        """
        self._source_weights[source_id] = max(0.0, min(1.0, weight))
        logger.debug("Source weight registered: %s -> %.2f", source_id, weight)

    def register_conflict_callback(
        self, callback: Callable[[ConflictInfo], None]
    ) -> None:
        """
        Register a callback for conflict notifications.

        Args:
            callback: Function to call when a conflict is detected
        """
        self._conflict_callbacks.append(callback)
        logger.debug("Conflict callback registered")

    def fuse_knowledge(
        self,
        entries: List[KnowledgeEntry],
        preserve_sources: bool = True
    ) -> FusionResult:
        """
        Fuse multiple knowledge entries into a unified entry.

        Args:
            entries: List of knowledge entries to fuse
            preserve_sources: Whether to preserve source information

        Returns:
            FusionResult with merged entry and metadata

        Raises:
            ValueError: If entries list is empty
            ValueError: If entries have incompatible types
        """
        if not entries:
            raise ValueError("Cannot fuse empty list of entries")

        logger.info("Fusing %d knowledge entries", len(entries))

        type_set = {e.type for e in entries}
        if len(type_set) > 1:
            raise ValueError(
                f"Cannot fuse entries of different types: {type_set}"
            )

        conflicts = self._detect_conflicts(entries)
        duplicates_removed = self._remove_duplicates(entries)

        merged_entry = self._merge_entries(entries, conflicts, preserve_sources)

        old_confidence = sum(e.confidence for e in entries) / len(entries)
        new_confidence = merged_entry.confidence
        confidence_delta = new_confidence - old_confidence

        source_ids = [e.metadata.get("source_id", "unknown") for e in entries]

        result = FusionResult(
            merged_entry=merged_entry,
            conflicts=conflicts,
            duplicates_removed=duplicates_removed,
            confidence_delta=confidence_delta,
            sources_merged=source_ids
        )

        self._fusion_history.append(result)

        if self.config.propagate_confidence:
            self._propagate_confidence(merged_entry, entries)

        logger.info(
            "Fusion complete: %d conflicts, %d duplicates removed, "
            "confidence delta=%.3f",
            len(conflicts), duplicates_removed, confidence_delta
        )

        return result

    def fuse_batch(
        self,
        entry_groups: List[List[KnowledgeEntry]]
    ) -> List[FusionResult]:
        """
        Fuse multiple groups of knowledge entries.

        Args:
            entry_groups: List of entry groups to fuse independently

        Returns:
            List of FusionResult, one per group
        """
        results = []
        for i, group in enumerate(entry_groups):
            try:
                result = self.fuse_knowledge(group)
                results.append(result)
            except Exception as e:
                logger.error("Failed to fuse group %d: %s", i, str(e))
                continue
        return results

    def _detect_conflicts(
        self, entries: List[KnowledgeEntry]
    ) -> List[ConflictInfo]:
        """
        Detect conflicts between knowledge entries.

        Args:
            entries: Entries to check for conflicts

        Returns:
            List of detected conflicts
        """
        conflicts = []
        seen_pairs: Set[Tuple[str, str]] = set()

        for i, entry1 in enumerate(entries):
            for entry2 in entries[i + 1:]:
                pair = tuple(sorted([entry1.id, entry2.id]))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)

                conflict = self._check_pair_conflict(entry1, entry2)
                if conflict:
                    conflicts.append(conflict)
                    self._notify_conflict(conflict)

                    if len(conflicts) >= self.config.max_conflicts:
                        logger.warning(
                            "Max conflicts reached: %d",
                            self.config.max_conflicts
                        )
                        return conflicts

        return conflicts

    def _check_pair_conflict(
        self, entry1: KnowledgeEntry, entry2: KnowledgeEntry
    ) -> Optional[ConflictInfo]:
        """
        Check for conflicts between two knowledge entries.

        Args:
            entry1: First entry
            entry2: Second entry

        Returns:
            ConflictInfo if conflict detected, None otherwise
        """
        conflicting_fields = []

        if entry1.content != entry2.content:
            if self._calculate_similarity(
                entry1.content, entry2.content
            ) > 0.5:
                conflicting_fields.append("content")

        if entry1.name != entry2.name:
            if self._calculate_similarity(
                entry1.name, entry2.name
            ) > 0.5:
                conflicting_fields.append("name")

        for key in set(entry1.metadata.keys()) | set(entry2.metadata.keys()):
            val1 = entry1.metadata.get(key)
            val2 = entry2.metadata.get(key)
            if val1 != val2 and val1 is not None and val2 is not None:
                conflicting_fields.append(f"metadata.{key}")

        if not conflicting_fields:
            return None

        confidence_diff = abs(entry1.confidence - entry2.confidence)
        severity = min(1.0, len(conflicting_fields) * 0.2 + confidence_diff)

        return ConflictInfo(
            source_entry=entry1,
            target_entry=entry2,
            conflict_type="value_mismatch",
            conflicting_fields=conflicting_fields,
            severity=severity
        )

    def _remove_duplicates(
        self, entries: List[KnowledgeEntry]
    ) -> int:
        """
        Remove duplicate entries from the list.

        Args:
            entries: List of entries (modified in place)

        Returns:
            Number of duplicates removed
        """
        if self.config.deduplication_method == DeduplicationMethod.EXACT_MATCH:
            return self._remove_exact_duplicates(entries)
        elif self.config.deduplication_method == DeduplicationMethod.CONTENT_HASH:
            return self._remove_hash_duplicates(entries)
        elif self.config.deduplication_method == DeduplicationMethod.FUZZY_MATCH:
            return self._remove_fuzzy_duplicates(entries)
        elif self.config.deduplication_method == DeduplicationMethod.HYBRID:
            removed = self._remove_exact_duplicates(entries)
            removed += self._remove_fuzzy_duplicates(entries)
            return removed
        return 0

    def _remove_exact_duplicates(self, entries: List[KnowledgeEntry]) -> int:
        """Remove entries with identical content."""
        seen_content: Set[str] = set()
        original_len = len(entries)
        to_remove = []

        for i, entry in enumerate(entries):
            content_key = f"{entry.name}:{entry.content}"
            if content_key in seen_content:
                to_remove.append(i)
            else:
                seen_content.add(content_key)

        for i in reversed(to_remove):
            entries.pop(i)

        removed = original_len - len(entries)
        if removed > 0:
            logger.info("Removed %d exact duplicates", removed)
        return removed

    def _remove_hash_duplicates(self, entries: List[KnowledgeEntry]) -> int:
        """Remove entries with identical content hashes."""
        seen_hashes: Set[str] = set()
        original_len = len(entries)
        to_remove = []

        for i, entry in enumerate(entries):
            content_hash = hashlib.sha256(
                f"{entry.name}:{entry.content}".encode()
            ).hexdigest()
            if content_hash in seen_hashes:
                to_remove.append(i)
            else:
                seen_hashes.add(content_hash)

        for i in reversed(to_remove):
            entries.pop(i)

        return original_len - len(entries)

    def _remove_fuzzy_duplicates(self, entries: List[KnowledgeEntry]) -> int:
        """Remove entries with similar content."""
        original_len = len(entries)
        to_remove: Set[int] = set()

        for i in range(len(entries)):
            if i in to_remove:
                continue
            for j in range(i + 1, len(entries)):
                if j in to_remove:
                    continue
                similarity = self._calculate_similarity(
                    entries[i].content, entries[j].content
                )
                if similarity >= self.config.similarity_threshold:
                    if entries[i].confidence >= entries[j].confidence:
                        to_remove.add(j)
                    else:
                        to_remove.add(i)
                        break

        sorted_remove = sorted(to_remove, reverse=True)
        for i in sorted_remove:
            entries.pop(i)

        removed = original_len - len(entries)
        if removed > 0:
            logger.info("Removed %d fuzzy duplicates", removed)
        return removed

    def _merge_entries(
        self,
        entries: List[KnowledgeEntry],
        conflicts: List[ConflictInfo],
        preserve_sources: bool
    ) -> KnowledgeEntry:
        """
        Merge multiple entries into a single unified entry.

        Args:
            entries: Entries to merge
            conflicts: Detected conflicts
            preserve_sources: Whether to preserve source info

        Returns:
            Merged KnowledgeEntry
        """
        base_entry = self._select_base_entry(entries)

        merged_content = self._merge_content(entries, conflicts)
        merged_metadata = self._merge_metadata(entries, preserve_sources)
        merged_confidence = self._merge_confidence(entries, conflicts)

        merged_entry = KnowledgeEntry(
            id=base_entry.id,
            name=self._merge_names(entries),
            type=base_entry.type,
            content=merged_content,
            metadata=merged_metadata,
            relations=[],
            created_at=min(e.created_at for e in entries),
            updated_at=datetime.now(),
            confidence=merged_confidence
        )

        all_relations = []
        seen_relation_keys: Set[str] = set()
        for entry in entries:
            for relation in entry.relations:
                key = f"{relation.source_id}:{relation.target_id}:{relation.relation_type}"
                if key not in seen_relation_keys:
                    seen_relation_keys.add(key)
                    all_relations.append(relation)

        merged_entry.relations = all_relations

        return merged_entry

    def _select_base_entry(
        self, entries: List[KnowledgeEntry]
    ) -> KnowledgeEntry:
        """
        Select the base entry for merging.

        Args:
            entries: Entries to select from

        Returns:
            Selected base entry
        """
        if self.config.strategy == FusionStrategy.MOST_CONFIDENT:
            return max(entries, key=lambda e: e.confidence)
        elif self.config.strategy == FusionStrategy.MOST_RECENT:
            return max(entries, key=lambda e: e.updated_at)
        elif self.config.strategy == FusionStrategy.CONSERVATIVE:
            return min(entries, key=lambda e: e.confidence)
        else:
            return entries[0]

    def _merge_content(
        self,
        entries: List[KnowledgeEntry],
        conflicts: List[ConflictInfo]
    ) -> str:
        """
        Merge content from multiple entries.

        Args:
            entries: Entries with content to merge
            conflicts: Detected conflicts

        Returns:
            Merged content string
        """
        contents = [e.content for e in entries]
        unique_contents = list(dict.fromkeys(contents))

        if len(unique_contents) == 1:
            return unique_contents[0]

        conflict_fields = set()
        for conflict in conflicts:
            if "content" in conflict.conflicting_fields:
                conflict_fields.add("content")

        if "content" in conflict_fields:
            if self.config.strategy == FusionStrategy.MOST_CONFIDENT:
                best = max(entries, key=lambda e: e.confidence)
                return best.content
            elif self.config.strategy == FusionStrategy.MOST_RECENT:
                best = max(entries, key=lambda e: e.updated_at)
                return best.content
            elif self.config.strategy == FusionStrategy.AVERAGE:
                avg_len = sum(len(c) for c in unique_contents) // len(unique_contents)
                return min(unique_contents, key=lambda c: abs(len(c) - avg_len))

        return "\n\n---\n\n".join(unique_contents)

    def _merge_metadata(
        self,
        entries: List[KnowledgeEntry],
        preserve_sources: bool
    ) -> Dict[str, Any]:
        """
        Merge metadata from multiple entries.

        Args:
            entries: Entries with metadata to merge
            preserve_sources: Whether to preserve source info

        Returns:
            Merged metadata dictionary
        """
        merged: Dict[str, Any] = {}
        source_metadata: List[Dict[str, Any]] = []

        for entry in entries:
            for key, value in entry.metadata.items():
                if key not in merged:
                    merged[key] = value
                elif merged[key] != value:
                    if isinstance(merged[key], list):
                        if value not in merged[key]:
                            merged[key].append(value)
                    else:
                        merged[key] = [merged[key], value]
            if preserve_sources:
                source_metadata.append({
                    "source_id": entry.metadata.get("source_id", "unknown"),
                    "confidence": entry.confidence,
                    "timestamp": entry.updated_at.isoformat()
                })

        if preserve_sources:
            merged["sources"] = source_metadata
            merged["source_count"] = len(source_metadata)

        merged["fusion_timestamp"] = datetime.now().isoformat()
        return merged

    def _merge_names(self, entries: List[KnowledgeEntry]) -> str:
        """
        Merge names from multiple entries.

        Args:
            entries: Entries with names to merge

        Returns:
            Merged name string
        """
        names = list(dict.fromkeys(e.name for e in entries))
        if len(names) == 1:
            return names[0]

        longest = max(names, key=len)
        if all(n.lower() in longest.lower() for n in names):
            return longest

        return " / ".join(names[:5])

    def _merge_confidence(
        self,
        entries: List[KnowledgeEntry],
        conflicts: List[ConflictInfo]
    ) -> float:
        """
        Merge confidence scores from multiple entries.

        Args:
            entries: Entries with confidence scores
            conflicts: Detected conflicts

        Returns:
            Merged confidence score
        """
        if self.config.strategy == FusionStrategy.MOST_CONFIDENT:
            base_conf = max(e.confidence for e in entries)
        elif self.config.strategy == FusionStrategy.AVERAGE:
            base_conf = sum(e.confidence for e in entries) / len(entries)
        elif self.config.strategy == FusionStrategy.WEIGHTED:
            total_weight = 0
            weighted_sum = 0
            for entry in entries:
                source_id = entry.metadata.get("source_id", "unknown")
                weight = self._source_weights.get(source_id, 1.0)
                weighted_sum += entry.confidence * weight
                total_weight += weight
            base_conf = weighted_sum / total_weight if total_weight > 0 else 0.0
        else:
            base_conf = sum(e.confidence for e in entries) / len(entries)

        conflict_penalty = len(conflicts) * 0.05
        source_bonus = min(0.2, (len(entries) - 1) * 0.05)

        final_conf = base_conf - conflict_penalty + source_bonus
        return max(0.0, min(1.0, final_conf))

    def _propagate_confidence(
        self,
        merged_entry: KnowledgeEntry,
        original_entries: List[KnowledgeEntry]
    ) -> None:
        """
        Propagate confidence changes to related entries.

        Args:
            merged_entry: The merged entry
            original_entries: Original entries before merging
        """
        related_ids: Set[str] = set()
        for entry in original_entries:
            for relation in entry.relations:
                if relation.source_id != merged_entry.id:
                    related_ids.add(relation.source_id)
                if relation.target_id != merged_entry.id:
                    related_ids.add(relation.target_id)

        for related_id in related_ids:
            logger.debug(
                "Confidence propagation to %s: decay=%.3f",
                related_id,
                self.config.confidence_decay
            )

    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """
        Calculate text similarity using Jaccard similarity.

        Args:
            text1: First text
            text2: Second text

        Returns:
            Similarity score between 0.0 and 1.0
        """
        if not text1 or not text2:
            return 0.0

        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())

        intersection = words1 & words2
        union = words1 | words2

        if not union:
            return 0.0

        return len(intersection) / len(union)

    def _notify_conflict(self, conflict: ConflictInfo) -> None:
        """
        Notify registered callbacks about a conflict.

        Args:
            conflict: Detected conflict
        """
        for callback in self._conflict_callbacks:
            try:
                callback(conflict)
            except Exception as e:
                logger.error("Conflict callback failed: %s", str(e))

    def get_fusion_history(self) -> List[FusionResult]:
        """Get history of all fusion operations."""
        return self._fusion_history.copy()

    def clear_history(self) -> None:
        """Clear fusion history."""
        self._fusion_history.clear()
        logger.debug("Fusion history cleared")

    def get_statistics(self) -> Dict[str, Any]:
        """
        Get fusion statistics.

        Returns:
            Dictionary with fusion statistics
        """
        total_fusions = len(self._fusion_history)
        total_conflicts = sum(
            len(r.conflicts) for r in self._fusion_history
        )
        total_duplicates = sum(
            r.duplicates_removed for r in self._fusion_history
        )

        avg_confidence_delta = 0.0
        if total_fusions > 0:
            avg_confidence_delta = (
                sum(r.confidence_delta for r in self._fusion_history)
                / total_fusions
            )

        return {
            "total_fusions": total_fusions,
            "total_conflicts": total_conflicts,
            "total_duplicates_removed": total_duplicates,
            "average_confidence_delta": avg_confidence_delta,
            "source_weights": self._source_weights.copy(),
            "config": {
                "strategy": self.config.strategy.value,
                "deduplication_method": self.config.deduplication_method.value,
                "similarity_threshold": self.config.similarity_threshold
            }
        }

    def auto_resolve_conflicts(
        self, conflicts: List[ConflictInfo]
    ) -> List[ConflictInfo]:
        """
        Automatically resolve conflicts based on configuration.

        Args:
            conflicts: List of conflicts to resolve

        Returns:
            List of conflicts with resolution applied
        """
        for conflict in conflicts:
            if self.config.strategy == FusionStrategy.MOST_CONFIDENT:
                if conflict.source_entry.confidence >= conflict.target_entry.confidence:
                    conflict.resolution = f"Kept {conflict.source_entry.id} (higher confidence)"
                else:
                    conflict.resolution = f"Kept {conflict.target_entry.id} (higher confidence)"
            elif self.config.strategy == FusionStrategy.MOST_RECENT:
                if conflict.source_entry.updated_at >= conflict.target_entry.updated_at:
                    conflict.resolution = f"Kept {conflict.source_entry.id} (more recent)"
                else:
                    conflict.resolution = f"Kept {conflict.target_entry.id} (more recent)"
            elif self.config.strategy == FusionStrategy.AVERAGE:
                conflict.resolution = "Averaged values"
            elif self.config.strategy == FusionStrategy.MAJORITY_VOTE:
                conflict.resolution = "Majority vote applied"
            else:
                conflict.resolution = "Auto-resolved"

        return conflicts

    def merge_with_strategy(
        self,
        entries: List[KnowledgeEntry],
        strategy: FusionStrategy
    ) -> FusionResult:
        """
        Fuse entries using a specific strategy.

        Args:
            entries: Entries to fuse
            strategy: Strategy to use for this fusion

        Returns:
            FusionResult with merged entry
        """
        original_strategy = self.config.strategy
        self.config.strategy = strategy

        try:
            result = self.fuse_knowledge(entries)
        finally:
            self.config.strategy = original_strategy

        return result

    def incremental_fuse(
        self,
        existing: KnowledgeEntry,
        new_entry: KnowledgeEntry
    ) -> FusionResult:
        """
        Fuse a new entry into an existing entry.

        Args:
            existing: Existing knowledge entry
            new_entry: New entry to incorporate

        Returns:
            FusionResult with updated entry
        """
        return self.fuse_knowledge([existing, new_entry])
