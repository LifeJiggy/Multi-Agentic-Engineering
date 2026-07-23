"""
Memory Consolidation for Multi-Agent Engineering System.

Provides merging, compression, and aging of memory entries to maintain
optimal memory store performance and relevance.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .store import (
    MemoryEntry,
    MemoryPriority,
    MemoryStore,
    MemoryType,
)

logger = logging.getLogger(__name__)


class MergeStrategy(Enum):
    """Strategies for merging memory entries."""
    CONCATENATE = auto()
    DEDUPLICATE = auto()
    SUMMARIZE = auto()
    CLUSTER = auto()
    IMPORTANCE_BASED = auto()


class AgingStrategy(Enum):
    """Strategies for memory aging."""
    LINEAR = auto()
    EXPONENTIAL = auto()
    STEP_FUNCTION = auto()
    ACCESS_BASED = auto()


@dataclass
class ConsolidationConfig:
    """Configuration for memory consolidation."""
    merge_strategy: MergeStrategy = MergeStrategy.DEDUPLICATE
    aging_strategy: AgingStrategy = AgingStrategy.EXPONENTIAL
    aging_threshold_hours: float = 24.0
    decay_rate: float = 0.05
    min_confidence: float = 0.1
    max_age_hours: float = 168.0
    merge_similarity_threshold: float = 0.8
    compression_ratio: float = 0.5
    max_entries_per_type: int = 10000
    consolidation_interval_hours: float = 6.0
    batch_size: int = 100
    preserve_critical: bool = True
    min_access_count: int = 1
    enable_compression: bool = True
    summary_max_length: int = 500


@dataclass
class ConsolidationResult:
    """Result of a consolidation operation."""
    entries_merged: int
    entries_deleted: int
    entries_compressed: int
    entries_aged: int
    entries_pruned: int
    total_freed: int
    duration_ms: float
    merge_groups: int = 0
    summary: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MergeCandidate:
    """A group of entries eligible for merging."""
    entries: List[MemoryEntry]
    similarity: float
    merge_key: str = ""
    suggested_content: str = ""


class TextSimilarity:
    """Text similarity computation for consolidation."""

    _STOP_WORDS = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "can", "shall", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "this", "that",
        "it", "its", "and", "but", "or", "not", "so", "if", "then",
    }

    @classmethod
    def word_set(cls, text: str) -> Set[str]:
        words = set(re.findall(r'\b[a-zA-Z]{3,}\b', text.lower()))
        return words - cls._STOP_WORDS

    @classmethod
    def jaccard(cls, a: str, b: str) -> float:
        words_a = cls.word_set(a)
        words_b = cls.word_set(b)
        if not words_a or not words_b:
            return 0.0
        return len(words_a & words_b) / len(words_a | words_b)

    @classmethod
    def shingled_jaccard(cls, a: str, b: str, k: int = 3) -> float:
        words_a = list(cls.word_set(a))
        words_b = list(cls.word_set(b))
        if len(words_a) < k or len(words_b) < k:
            return cls.jaccard(a, b)
        shingles_a = {" ".join(words_a[i : i + k]) for i in range(len(words_a) - k + 1)}
        shingles_b = {" ".join(words_b[i : i + k]) for i in range(len(words_b) - k + 1)}
        if not shingles_a or not shingles_b:
            return 0.0
        return len(shingles_a & shingles_b) / len(shingles_a | shingles_b)


class MemoryAger:
    """Ages memory entries based on configured strategy."""

    def __init__(self, config: ConsolidationConfig) -> None:
        self._config = config

    def apply_aging(self, entry: MemoryEntry) -> float:
        if self._config.aging_strategy == AgingStrategy.LINEAR:
            return self._linear_aging(entry)
        elif self._config.aging_strategy == AgingStrategy.EXPONENTIAL:
            return self._exponential_aging(entry)
        elif self._config.aging_strategy == AgingStrategy.STEP_FUNCTION:
            return self._step_aging(entry)
        elif self._config.aging_strategy == AgingStrategy.ACCESS_BASED:
            return self._access_based_aging(entry)
        return entry.confidence

    def _linear_aging(self, entry: MemoryEntry) -> float:
        age_hours = entry.age_seconds / 3600.0
        penalty = self._config.decay_rate * age_hours
        return max(self._config.min_confidence, entry.confidence - penalty)

    def _exponential_aging(self, entry: MemoryEntry) -> float:
        age_hours = entry.age_seconds / 3600.0
        decay = 2.71828 ** (-self._config.decay_rate * age_hours)
        return max(self._config.min_confidence, entry.confidence * decay)

    def _step_aging(self, entry: MemoryEntry) -> float:
        age_hours = entry.age_seconds / 3600.0
        thresholds = [24, 72, 168, 336, 720]
        reductions = [0.1, 0.2, 0.3, 0.4, 0.5]
        reduction = 0.0
        for threshold, red in zip(thresholds, reductions):
            if age_hours >= threshold:
                reduction = red
        return max(self._config.min_confidence, entry.confidence * (1 - reduction))

    def _access_based_aging(self, entry: MemoryEntry) -> float:
        age_hours = entry.age_seconds / 3600.0
        base_decay = 2.71828 ** (-self._config.decay_rate * age_hours * 0.5)
        access_boost = min(entry.access_count, 10) * 0.05
        return max(self._config.min_confidence, entry.confidence * base_decay * (1 + access_boost))


class MemoryMerger:
    """Merges similar memory entries."""

    def __init__(self, config: ConsolidationConfig) -> None:
        self._config = config
        self._similarity = TextSimilarity()

    def find_merge_candidates(
        self, entries: List[MemoryEntry]
    ) -> List[MergeCandidate]:
        if not entries:
            return []

        candidates: List[MergeCandidate] = []
        used: Set[str] = set()

        for i, entry_a in enumerate(entries):
            if entry_a.entry_id in used:
                continue
            if entry_a.memory_type == MemoryType.WORKING:
                continue

            group: List[MemoryEntry] = [entry_a]
            for j in range(i + 1, len(entries)):
                entry_b = entries[j]
                if entry_b.entry_id in used:
                    continue
                if entry_a.memory_type != entry_b.memory_type:
                    continue

                sim = self._similarity.shingled_jaccard(
                    entry_a.content, entry_b.content
                )
                if sim >= self._config.merge_similarity_threshold:
                    group.append(entry_b)

            if len(group) > 1:
                used.update(e.entry_id for e in group)
                candidates.append(MergeCandidate(
                    entries=group,
                    similarity=self._similarity.jaccard(
                        group[0].content, group[-1].content
                    ),
                    merge_key=f"merge_{group[0].entry_id}",
                ))

        return candidates

    def merge_entries(self, candidate: MergeCandidate) -> MemoryEntry:
        entries = candidate.entries
        primary = max(entries, key=lambda e: e.effective_priority())

        all_contents = [e.content for e in entries]
        merged_content = self._concatenate_contents(all_contents)

        all_tags: Set[str] = set()
        all_metadata: Dict[str, Any] = {}
        all_associations: Set[str] = set()
        for entry in entries:
            all_tags |= entry.tags
            all_metadata.update(entry.metadata)
            all_associations |= entry.associations

        all_associations -= {e.entry_id for e in entries}

        merged = MemoryEntry(
            content=merged_content,
            memory_type=primary.memory_type,
            key=primary.key,
            metadata=all_metadata,
            priority=primary.priority,
            tags=all_tags,
            source=primary.source,
            confidence=max(e.confidence for e in entries),
            associations=all_associations,
        )
        merged.metadata["merged_from"] = [e.entry_id for e in entries]
        merged.metadata["merge_count"] = len(entries)
        return merged

    def _concatenate_contents(self, contents: List[str]) -> str:
        unique: List[str] = []
        seen: Set[str] = set()
        for content in contents:
            content_hash = hashlib.md5(content[:200].encode()).hexdigest()
            if content_hash not in seen:
                seen.add(content_hash)
                unique.append(content)

        if len(unique) == 1:
            return unique[0]

        parts: List[str] = []
        for i, content in enumerate(unique):
            if i == 0:
                parts.append(content)
            else:
                first_sentence = content.split(".")[0].strip()
                if first_sentence:
                    parts.append(f"[Also] {first_sentence}.")

        merged = " ".join(parts)
        max_len = self._config.summary_max_length * 2
        if len(merged) > max_len:
            merged = merged[:max_len] + "..."
        return merged


class MemoryCompressor:
    """Compresses memory entries to reduce storage."""

    def __init__(self, config: ConsolidationConfig) -> None:
        self._config = config

    def compress(self, entry: MemoryEntry) -> MemoryEntry:
        if entry.compressed:
            return entry
        if not self._config.enable_compression:
            return entry

        original_length = len(entry.content)
        compressed = self._remove_redundancy(entry.content)
        if len(compressed) >= original_length * 0.9:
            return entry

        entry.content = compressed
        entry.compressed = True
        entry.metadata["original_length"] = original_length
        entry.metadata["compressed_length"] = len(compressed)
        return entry

    def _remove_redundancy(self, text: str) -> str:
        sentences = re.split(r'(?<=[.!?])\s+', text)
        if len(sentences) <= 1:
            return text

        unique_sentences: List[str] = []
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            is_redundant = False
            for existing in unique_sentences:
                words_a = set(sentence.lower().split())
                words_b = set(existing.lower().split())
                if words_a and words_b:
                    overlap = len(words_a & words_b) / min(len(words_a), len(words_b))
                    if overlap > 0.8:
                        is_redundant = True
                        break
            if not is_redundant:
                unique_sentences.append(sentence)

        result = " ".join(unique_sentences)
        if len(result) > self._config.summary_max_length:
            result = result[:self._config.summary_max_length] + "..."
        return result

    def batch_compress(self, entries: List[MemoryEntry]) -> List[MemoryEntry]:
        compressed_count = 0
        results: List[MemoryEntry] = []
        for entry in entries:
            compressed = self.compress(entry)
            if compressed.compressed and not entry.compressed:
                compressed_count += 1
            results.append(compressed)
        logger.info("Compressed %d/%d entries", compressed_count, len(entries))
        return results


class MemoryPruner:
    """Prunes old and low-value memory entries."""

    def __init__(self, config: ConsolidationConfig) -> None:
        self._config = config

    def identify_prunable(
        self, entries: List[MemoryEntry]
    ) -> List[MemoryEntry]:
        prunable: List[MemoryEntry] = []
        for entry in entries:
            if self._should_prune(entry):
                prunable.append(entry)
        return prunable

    def _should_prune(self, entry: MemoryEntry) -> bool:
        if entry.memory_type == MemoryType.WORKING:
            return False
        if self._config.preserve_critical and entry.priority == MemoryPriority.CRITICAL:
            return False
        age_hours = entry.age_seconds / 3600.0
        if age_hours > self._config.max_age_hours:
            return True
        if entry.confidence < self._config.min_confidence:
            return True
        if entry.access_count < self._config.min_access_count and age_hours > self._config.aging_threshold_hours:
            return True
        return False

    def prune_by_type(
        self,
        entries: List[MemoryEntry],
        max_entries: int,
    ) -> List[MemoryEntry]:
        if len(entries) <= max_entries:
            return []
        sorted_entries = sorted(entries, key=lambda e: e.effective_priority())
        excess = len(entries) - max_entries
        return sorted_entries[:excess]


class MemoryConsolidator:
    """
    Consolidates memory entries through merging, compression, and aging.

    Orchestrates the full consolidation lifecycle to maintain optimal
    memory store performance and relevance.
    """

    def __init__(
        self,
        config: ConsolidationConfig | None = None,
        store: MemoryStore | None = None,
    ) -> None:
        self._config = config or ConsolidationConfig()
        self._store = store
        self._ager = MemoryAger(self._config)
        self._merger = MemoryMerger(self._config)
        self._compressor = MemoryCompressor(self._config)
        self._pruner = MemoryPruner(self._config)
        self._consolidation_count = 0
        self._last_consolidation: float = 0
        self._total_freed = 0
        logger.info(
            "MemoryConsolidator initialized: strategy=%s, aging=%s",
            self._config.merge_strategy.name,
            self._config.aging_strategy.name,
        )

    @property
    def config(self) -> ConsolidationConfig:
        return self._config

    @config.setter
    def config(self, value: ConsolidationConfig) -> None:
        self._config = value
        self._ager = MemoryAger(value)
        self._merger = MemoryMerger(value)
        self._compressor = MemoryCompressor(value)
        self._pruner = MemoryPruner(value)

    @property
    def store(self) -> MemoryStore | None:
        return self._store

    @store.setter
    def store(self, value: MemoryStore) -> None:
        self._store = value

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_consolidations": self._consolidation_count,
            "last_consolidation": self._last_consolidation,
            "total_freed": self._total_freed,
        }

    def consolidate(self, store: MemoryStore | None = None) -> ConsolidationResult:
        start = time.time()
        self._consolidation_count += 1
        target_store = store or self._store
        if target_store is None:
            logger.error("No memory store provided for consolidation")
            return ConsolidationResult(
                entries_merged=0, entries_deleted=0, entries_compressed=0,
                entries_aged=0, entries_pruned=0, total_freed=0,
                duration_ms=0, summary="No store provided",
            )

        entries = target_store.list_all(limit=100000)
        logger.info("Starting consolidation with %d entries", len(entries))

        merged = 0
        merge_groups = 0
        deleted = 0

        if self._config.merge_strategy in (MergeStrategy.DEDUPLICATE, MergeStrategy.CONCATENATE):
            candidates = self._merger.find_merge_candidates(entries)
            for candidate in candidates:
                merged_entry = self._merger.merge_entries(candidate)
                for entry in candidate.entries:
                    target_store.delete(entry.entry_id)
                    deleted += 1
                target_store.store(merged_entry)
                merged += len(candidate.entries) - 1
                merge_groups += 1

        aged = self._apply_aging(target_store, entries)

        compressed = 0
        if self._config.enable_compression:
            compressed = self._apply_compression(target_store)

        pruned = self._apply_pruning(target_store)

        elapsed = (time.time() - start) * 1000
        total_freed = deleted + pruned
        self._total_freed += total_freed
        self._last_consolidation = time.time()

        result = ConsolidationResult(
            entries_merged=merged,
            entries_deleted=deleted,
            entries_compressed=compressed,
            entries_aged=aged,
            entries_pruned=pruned,
            total_freed=total_freed,
            duration_ms=elapsed,
            merge_groups=merge_groups,
            summary=(
                f"Consolidation complete: {merged} merged across {merge_groups} groups, "
                f"{aged} aged, {compressed} compressed, {pruned} pruned"
            ),
        )

        logger.info(
            "Consolidation #%d: merged=%d, aged=%d, compressed=%d, pruned=%d, %.1fms",
            self._consolidation_count,
            merged,
            aged,
            compressed,
            pruned,
            elapsed,
        )

        return result

    def _apply_aging(self, store: MemoryStore, entries: List[MemoryEntry]) -> int:
        aged_count = 0
        for entry in entries:
            new_confidence = self._ager.apply_aging(entry)
            if abs(new_confidence - entry.confidence) > 0.001:
                entry.confidence = new_confidence
                store.update(entry)
                aged_count += 1
        return aged_count

    def _apply_compression(self, store: MemoryStore) -> int:
        compressed_count = 0
        for memory_type in MemoryType:
            entries = store.list_all(memory_type=memory_type, limit=1000)
            for entry in entries:
                if not entry.compressed and len(entry.content) > 200:
                    compressed = self._compressor.compress(entry)
                    if compressed.compressed:
                        store.update(compressed)
                        compressed_count += 1
        return compressed_count

    def _apply_pruning(self, store: MemoryStore) -> int:
        pruned = 0
        for memory_type in MemoryType:
            entries = store.list_all(memory_type=memory_type, limit=10000)
            prunable = self._pruner.identify_prunable(entries)
            for entry in prunable:
                store.delete(entry.entry_id)
                pruned += 1

            type_excess = self._pruner.prune_by_type(
                [e for e in entries if e not in prunable],
                self._config.max_entries_per_type,
            )
            for entry in type_excess:
                store.delete(entry.entry_id)
                pruned += 1

        return pruned

    def needs_consolidation(self) -> bool:
        if self._last_consolidation == 0:
            return True
        hours_since = (time.time() - self._last_consolidation) / 3600.0
        return hours_since >= self._config.consolidation_interval_hours

    def analyze_memory_health(self, store: MemoryStore) -> Dict[str, Any]:
        entries = store.list_all(limit=100000)
        total = len(entries)
        if total == 0:
            return {"status": "empty", "total": 0}

        type_counts: Dict[str, int] = defaultdict(int)
        confidence_sum = 0.0
        old_count = 0
        expired_count = 0
        compressed_count = 0

        for entry in entries:
            type_counts[entry.memory_type.name] += 1
            confidence_sum += entry.confidence
            if entry.age_seconds > self._config.max_age_hours * 3600:
                old_count += 1
            if entry.is_expired:
                expired_count += 1
            if entry.compressed:
                compressed_count += 1

        avg_confidence = confidence_sum / total
        health_score = avg_confidence * (1 - old_count / max(total, 1) * 0.3)

        return {
            "total_entries": total,
            "type_distribution": dict(type_counts),
            "avg_confidence": round(avg_confidence, 3),
            "old_entries": old_count,
            "expired_entries": expired_count,
            "compressed_entries": compressed_count,
            "health_score": round(health_score, 3),
            "needs_consolidation": self.needs_consolidation(),
            "recommendation": self._health_recommendation(
                total, old_count, expired_count, avg_confidence
            ),
        }

    def _health_recommendation(
        self,
        total: int,
        old: int,
        expired: int,
        avg_confidence: float,
    ) -> str:
        if total == 0:
            return "Memory store is empty. Add entries to begin."
        if expired > total * 0.1:
            return f"High expired count ({expired}). Run consolidation to prune."
        if old > total * 0.3:
            return f"Many old entries ({old}). Consider increasing aging threshold."
        if avg_confidence < 0.3:
            return f"Low average confidence ({avg_confidence:.2f}). Review entry quality."
        return "Memory health is good."
